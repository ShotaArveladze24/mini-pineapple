"""Pineapple Hub: one login and one address for all the apps on the Pi.

The hub owns every path under /hub (login, app picker, Admin menu) and forwards all the
other paths to the app the user is in, so each app keeps its own URLs unchanged.
See docs/PLATFORM.md."""
