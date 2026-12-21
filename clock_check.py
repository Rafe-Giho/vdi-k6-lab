"""Linux reports TIME_ERROR when the shared kernel clock is unsynchronised."""
from ctypes import CDLL, create_string_buffer
state = CDLL(None).adjtimex(create_string_buffer(512))
if state not in range(5):
    raise SystemExit("Host NTP unavailable")
print("yes")
