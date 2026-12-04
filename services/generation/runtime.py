"""Wall-clock supervision for the worker's provider clients."""

from multiprocessing import get_context
import os
from time import monotonic


class ProviderFailure(RuntimeError):
    """A provider failure with a safe, stable code."""


def _provider_entry(sender, request, args):
    # Each client receives its own explicit credentials with the request.
    for name in ("OPENAI_API_KEY", "AZURE_SPEECH_KEY"):
        os.environ.pop(name, None)
    with sender:
        try:
            result = request(*args)
        except ProviderFailure as error:
            sender.send((False, str(error)))
        except TimeoutError:
            sender.send((False, "timeout"))
        except Exception:
            sender.send((False, "failed"))
        else:
            sender.send((True, result))


def run_provider(request, args, timeout, checkpoint):
    """Isolate blocking provider I/O so cancellation also stops native SDK calls."""
    checkpoint()
    deadline = monotonic() + timeout
    context = get_context("spawn")
    receiver, sender = context.Pipe(duplex=False)
    with receiver, sender:
        process = context.Process(target=_provider_entry, args=(sender, request, args))
        try:
            process.start()
            sender.close()
            while True:
                checkpoint()
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise ProviderFailure("timeout")
                if not receiver.poll(min(0.05, remaining)):
                    continue
                try:
                    success, result = receiver.recv()
                except EOFError:
                    raise ProviderFailure("failed") from None
                checkpoint()
                if monotonic() >= deadline:
                    raise ProviderFailure("timeout")
                if not success:
                    raise ProviderFailure(result)
                return result
        finally:
            if process.pid is not None:
                if process.is_alive():
                    process.kill()
                process.join()
            process.close()
