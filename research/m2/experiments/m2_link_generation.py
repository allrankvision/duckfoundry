"""Offline Bridge 0.5.0 comparison only. No connection creation or app hooks."""


def drop_current(connection, failed):
    # A send may finish against a retired link after a new reader is live.
    with connection._transport_lock:
        if failed is None or connection._transport is not failed:
            return
        connection._is_connected_flag.clear()
        connection._transport = None
    failed.close()


def capture(connection):
    with connection._transport_lock:
        if connection._is_connected_flag.is_set():
            return connection._transport
        return None


def publish(connection, origin, out, value):
    # Only append to a private results list under this lock. Never invoke
    # an arbitrary handler, perform I/O, or take a second lock.
    with connection._transport_lock:
        if (
            origin is None
            or origin is not connection._transport
            or not connection._is_connected_flag.is_set()
        ):
            return False
        out.append(value)
        return True
