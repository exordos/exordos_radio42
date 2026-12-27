# Radio42 API v1

The first version serves Radio42 Rock. Each performance has a 32-character
lowercase hex ID. Use that ID for playback, votes and comments. The catalog
ID under `lyrics.id` identifies the source text and can have many performances.

## Authentication

The element serves HTTPS on the [configured endpoint](radio42.md#access-and-storage).
API clients send `Authorization: Bearer <access-token>` with an Exordos IAM
user token. The server validates the token with the configured Core for each
request. Anonymous and service principals cannot use the player. A listener's
ID and display name come from IAM. The service shares a catalog and discussions
among all authenticated users of this installation.

Browsers start at `GET /auth/login` or open `/`. Radio42 redirects to IAM,
accepts the authorization code at `GET /auth/callback` and verifies the state,
nonce and subject. An opaque Secure, HttpOnly, SameSite=Lax cookie identifies
a session. Sessions last up to an hour and end on service restart or token
expiry. Send `POST /auth/logout` with `{}` to end the Radio42 session (204).
Global IAM sign-out is separate.

POST and PUT require a UTF-8 JSON object with `Content-Type: application/json`
and a body of at most 16 KiB. Cookie and loopback clients must send the exact
Radio42 origin. Bearer clients may omit Origin. Store tokens outside request
URLs, logs and command lines. The standalone loopback player uses one local
identity for development.

## Endpoints

All paths in this table are relative to `/api/v1`. Successful requests return
JSON and status 200 unless indicated otherwise.

| Method | Path | Result |
| --- | --- | --- |
| GET | `/me` | Listener `id` and `name` |
| GET | `/tracks` | Recordings, newest first, in `items` |
| GET | `/tracks/{id}` | Recording with full source text in `lyrics.text` |
| GET | `/me/tracks` | Liked recordings and completed personal orders, each included once |
| PUT | `/tracks/{id}/vote` | Updated recording summary. Send `{"vote":"like"}`, `{"vote":"dislike"}` or `{"vote":"none"}` |
| POST | `/tracks/{id}/comments` | Created comment (201). Send `{"text":"Great performance!"}` |
| GET | `/tracks/{id}/comments` | Comments on that recording, newest first |
| GET | `/me/comments` | The current listener's comments across recordings |

Recording summaries include `id`, `title`, `station`, `style`, `seconds`, `audio`,
`original`, `production`, `music_and_vocals` and `lyrics`. The latter contains
the source title, author, artist, album, year, source links, rights and license.
Missing catalog fields are null. The text is the catalog source, which can
differ from the words sung. Fetch the relative `audio` path on the same origin
with the same authentication. GET and HEAD support a single byte range.

Each recording also includes aggregate `likes` and `dislikes`, the caller's
`vote` and an `ordered` flag for the caller. Repeating a vote is idempotent.
A different vote replaces the old one. The value `none` clears the vote.

Comments contain `id`, `track`, `author`, `text`, `created` (UTC) and `mine`.
Display comment text and author names as plain text. The server trims
surrounding whitespace and accepts 1–1000 characters. For both comment lists,
use `?limit=30` (1–100) and pass the response's `next_before` as `before` on
the next request. A null cursor means the list has ended.

## Player compatibility

The bundled player still uses `GET /api/library` for texts and rock styles,
`GET /api/state` for the shared rotation and personal favorites, and
`POST /api/action` for playback heartbeats, favorites and the generation
queue. A request such as `{"action":"order","genre":"rock","song":"998"}`
queues a performance when the model is enabled. Only the requesting listener
can cancel a pending request with `{"action":"cancel"}`. New clients should
use the idempotent vote endpoint for reactions.

## Errors

The versioned API returns a JSON object with an `error` message. Status 400
means malformed input, 401 requires authentication, 403 indicates an invalid
host or origin, 404 an unknown recording or route, 415 an unsupported media
type and 503 an unavailable IAM or storage backend. The player action endpoint
returns 409 for conflicting orders or a disabled generator.
