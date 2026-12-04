# CA-204 storyboard planner

Run these commands from the repository root with Python 3.10 or newer.

```sh
python3 -m pip install -r services/generation/ca204/requirements.txt
python3 -m services.generation.ca204 --fixture valid
python3 -m pytest -q services/generation/ca204/tests
```

The credential-free command validates the fixed push/pop lesson and prints the complete frozen storyboard. The [approved input](fixtures/approved_evidence.json) follows the shared v1 approved-evidence contract. The [model-output example](fixtures/storyboard.json) uses a citation placeholder that the fixture planner replaces with the source ID from the approved input.

## Planner interface

Both planners implement `plan(approved_evidence, question, budget, *, processing_permitted=False)` and return a `FrozenStoryboard` or `PlanningError`. The caller resolves and authorizes the approved snapshot before calling the planner. The supplied question must match the snapshot question exactly. The fixture planner recognizes the synthetic stack lesson and runs locally. The OpenAI planner takes a configured Responses API model and requires explicit processing permission for each call.

The default output budget allows six scenes, 1,800 narration characters across the lesson, and 4,096 provider output tokens. The v1 ceiling is eight scenes and 2,400 narration characters. Each scene has one to four narration cues and visuals, with up to 360 characters per cue. The input limit is 1,000 question characters and 12 excerpts, with 2,400 characters per excerpt and 12,000 total. Oversized evidence returns `invalid_evidence`. Identical excerpts from the same source are sent once. Each distinct nonblank passage is sent in full so the approved text and its context stay intact.

The adapter sends the question and each excerpt's text and opaque source ID to OpenAI. A source ID resolves locally to an exact document, revision, and one-based PDF page. Multiple passages from one page share that ID. The request sets `store: false` and keeps identifiers for the account, course, preview, and raw document out of the payload. The adapter uses the Responses API's strict JSON schema format and checks budgets, references, and scene constraints locally. [Structured Outputs guide](https://developers.openai.com/api/docs/guides/structured-outputs) · [Responses API reference](https://developers.openai.com/api/reference/resources/responses/methods/create)

## Frozen output for CA-304

The serialized result from `FrozenStoryboard.to_dict()` includes `schema_version`, `script_revision`, a learning objective, one worked example, ordered scenes, and a source map. Scene types are `concept` and `worked_example`. Visual types are `labeled_diagram`, `state_transition`, and `worked_step`. Each scene contains its narration in order, and each visual references a narration cue in that scene. Scene IDs and narration cue IDs are unique within the script.

Use the frozen narration and cue order for TTS and carry `script_revision` to the audio and timeline manifests. Each scene's `timing` starts as `null`. Add measured offsets to the downstream timing manifest. The revision is the SHA-256 of the serialized storyboard payload before adding `script_revision`, using sorted keys, compact separators, and ASCII JSON escaping. Editing the narration through validation produces a new revision.

## Failure results

Failures use the shared v1 error shape. For example, `--fixture conflicting` returns:

```json
{
  "contract_version": "1.0.0",
  "error": {
    "code": "conflicting_evidence",
    "message": "The approved passages disagree on a point needed to answer this question."
  }
}
```

| Code | Condition | Synthetic check |
| --- | --- | --- |
| `insufficient_evidence` | Empty or blank excerpts, or the passages cannot support a lesson for the question | `--fixture empty` or `--fixture irrelevant` |
| `conflicting_evidence` | Passages disagree on a point the lesson needs | `--fixture conflicting` |
| `invalid_evidence` | Invalid snapshot, mismatched question, or input above planner limits | Planner tests |
| `processing_not_permitted` | The caller has not permitted OpenAI processing | Planner tests |
| `generation_failed` | HTTP or transport failure, or a failed or canceled Responses request | Planner tests |
| `generation_timeout` | Connection, response read, or 45-second planning request deadline | Planner tests |
| `generation_credentials` | OpenAI returned HTTP 401 or 403 | Planner tests |
| `generation_throttled` | OpenAI returned HTTP 429 | Planner tests |

The OpenAI planner accepts an optional `checkpoint` callback for job cancellation. Raise the caller's cancellation exception from that callback to interrupt and reap a running provider request.
| `generation_refused` | A refusal in the completed response | Planner tests |
| `generation_incomplete` | An incomplete response or message, including an output cut off at the token limit | Planner tests |
| `invalid_storyboard` | A malformed response or storyboard, unsupported parameters, or unresolved references | `--fixture invalid-scene`, `--fixture unknown-citation`, and planner tests |

Fixture failure commands print the structured result and exit with status 1.

## Live OpenAI smoke

Set `OPENAI_API_KEY` and `OPENAI_MODEL` to development credentials and a model supporting Responses API Structured Outputs. Run the live check explicitly.

```sh
python3 -m services.generation.ca204 --openai-smoke
```

It sends the synthetic stack lesson and applies the same local validator used by the planner. Live verification is pending because the development environment has no OpenAI API key or model configured.
