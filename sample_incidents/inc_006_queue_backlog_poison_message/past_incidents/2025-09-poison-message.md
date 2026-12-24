# Consumer stuck on a malformed event
Date: 2025-09-16

Impact: live dashboards stale for 2 hours.
Root cause: a producer change sent a null list; the consumer raised on it and nacked forever. The subscription had no dead-letter policy and ordering was on, so one bad message blocked every later message.
Resolution: made parsing null-safe, added a dead-letter topic (max 5 delivery attempts) with an alert, replayed the backlog.
