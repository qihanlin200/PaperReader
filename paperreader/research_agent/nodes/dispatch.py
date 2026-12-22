"""Dependency-ready scheduling. Workers never mutate the run or own the trace cursor."""
from concurrent.futures import ThreadPoolExecutor
from queue import Queue


def dispatch(pending, graph, width, limit, prepare, receive):
    """prepare(i) returns an isolated worker(send) or None to skip this node.

    The coordinator runs prepare and receive. Both can publish stable checkpoints.
    For a failed call, drain the other in-flight events before surfacing its error.
    """
    waiting = dict.fromkeys(pending)
    running = set()
    events = Queue()
    failure = None

    def launch(i, worker):
        if limit:
            limit.check()
        return worker(lambda kind, value: events.put((i, kind, value)))

    with ThreadPoolExecutor(max_workers=width, thread_name_prefix="research") as pool:
        while waiting or running:
            if failure is None:
                for i in list(waiting):
                    if len(running) == width:
                        break
                    if any(p in waiting or p in running for p in graph[i]):
                        continue
                    if limit:
                        limit.check()
                    del waiting[i]
                    worker = prepare(i)
                    if worker is None:
                        continue
                    running.add(i)
                    pool.submit(launch, i, worker).add_done_callback(
                        lambda job, n=i: events.put((n, "finished", job)))
            if not running:
                break
            i, kind, value = events.get()
            if kind == "finished":
                running.remove(i)
                if value.exception():
                    if failure is None:
                        failure = (i, value.exception())
                    continue
                receive(i, "result", value.result())
            else:
                receive(i, kind, value)
    if failure:
        i, error = failure
        receive(i, "trace_scope_error", None)
        raise error
