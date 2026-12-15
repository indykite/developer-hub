# delegated-token

One delegated token, carried through every hop of a workflow.

The IndyKite Agent Gateway issues a delegated token for each workflow and
sends it to the agent it protects in the `X-IK-Token` header. When that agent
calls another agent or an MCP server through the next gateway, the call must
carry the token, or the gateway refuses it. The
[`indykite-delegated-token`](https://github.com/indykite/indykite-delegated-token)
package does that for Python: it receives the token on the way in and sends it
on the way out, to gateways and to nothing else.

This demo makes that visible. A person logs in, asks a freight desk one
question, and the console shows the token at every hop: who it is for, which
gateways it went through, and where it stopped.

```text
person ──Auth0 login──▶ access token (aud ibac-people)
console ──A2A · Bearer = the person's token──▶ iag-concierge ──▶ Freight Concierge
                                                │ X-IK-Token  chain: [concierge]
   route track     Freight Concierge ──▶ iag-tracking ──▶ Tracking MCP server
                                                │ X-IK-Token  chain: [tracking, concierge]
   route customs   Freight Concierge ──▶ iag-customs ──▶ Customs Agent
                                                │ X-IK-Token  chain: [customs, concierge]
                   Customs Agent ──▶ iag-tracking ──▶ Tracking MCP server
                                                │ X-IK-Token  chain: [tracking, customs, concierge]
   route rates     Freight Concierge ──▶ Partner rates service   (no gateway, no token)
```

## What it shows

The console has eight scenes. Each is one request to the Freight Concierge.

| # | Scene | What happens |
| --- | --- | --- |
| 1 | Two hops | The concierge calls the tracking MCP server. The server receives the token with two gateways in its chain. |
| 2 | Three hops | The concierge asks the Customs Agent, which calls the tracking MCP server. Three gateways in the chain. |
| 3 | Without the package | The concierge makes the same MCP call with a plain client. `iag-tracking` answers 401. |
| 4 | Broken at the second hop | The concierge uses the package, the Customs Agent does not. The token arrives at customs and stops there. |
| 5 | A service outside the gateways | The concierge calls a partner that no gateway protects, with the header set by hand. The package removes it. |
| 6 | The leak the package prevents | The same call with a plain client. The partner receives a token that acts for the person. |
| 7 | Token arrives, policy says no | Percival may track shipments but not ask customs. The token reaches `iag-customs`, which answers 403. |
| 8 | No token at the door | The console sends no token. The entry gateway answers 401. |

Scenes 3, 4 and 6 are the point of the demo: the difference between the
working call and the broken one is one line of code, shown on the page next
to the result.

Scene 7 shows that carrying the token is not the same as being allowed. Each
gateway asks the platform whether this person may reach it over this chain of
gateways, and the answer comes from the graph.

## How the package is used

All the code is in [`fleet/`](fleet/). Three places matter.

Receiving the token, in an A2A agent ([`fleet/agent.py`](fleet/agent.py)):

```python
from indykite_delegated_token.server.asgi import DelegatedTokenASGIMiddleware

Starlette(routes=routes, middleware=[Middleware(DelegatedTokenASGIMiddleware, strip_header=True)])
```

Receiving the token, in an MCP server ([`fleet/tracking_mcp.py`](fleet/tracking_mcp.py)):

```python
from indykite_delegated_token import install

server = MCPServer("freight-tracking")
install(server)
```

Sending it on ([`fleet/hops.py`](fleet/hops.py)):

```python
from indykite_delegated_token.client.a2a import DelegatedTokenInterceptor
from indykite_delegated_token.client.httpx2 import http_client

# to an MCP server behind a gateway
async with http_client(registry=registry) as client, streamable_http_client(url, http_client=client) as (read, write):
    ...

# to an A2A agent behind a gateway
client = ClientFactory(config).create(card, interceptors=[DelegatedTokenInterceptor(allow_http=allow_http)])
```

The package sends the token only to a target that announces the delegated
token extension. A gateway announces it: on the agent card it serves, and in
the OAuth protected resource metadata of an MCP server. The partner service
announces nothing, so it never gets the token.

`hops.py` holds every outbound call twice, once with the package and once
without, so the console can switch between them per request. A real agent
only has the first form.

## Folders

| Folder | What it is |
| --- | --- |
| `fleet/` | One image, four containers: the Freight Concierge and the Customs Agent (`agent.py`), the tracking MCP server (`tracking_mcp.py`) and the partner service (`partner.py`). No model: a request names its route, so every run takes the same path. Tests in `fleet/tests`. |
| `console/` | The web console (FastAPI and a static page): Auth0 login, the request to the entry gateway, the hop lane (`app/lane.py`), the audit webhook and stream. Tests in `console/tests`. |
| `auth0_bridge/` | The token endpoint the gateways get their own tokens from. It keeps each token until it is about to expire. Copied from `a2a/ibac-demo`. |
| `token-service/` | The template of the Token Service configuration. |
| `iag-base-docker.yaml` | The settings the three gateways share. |
| `../../instant-stack/data/delegated-token/` | The dataset: four people, three Agent nodes, two workflows, one policy, two token introspects. |

## The dataset

| Kind | Content |
| --- | --- |
| `Person` | Millicent and Vivienne (both workflows), Percival (tracking only), Preston (nothing). Their `external_id` is their Auth0 subject. |
| `Agent` | One node per gateway. Its `external_id` is the subject of the gateway's own Auth0 token, `<client_id>@clients`. |
| `Workflow` | `wf-track`: concierge, then tracking. `wf-customs`: concierge, then customs, then tracking. |
| Policy | `person-can-reach-agent`: a person may reach a gateway when a workflow they can trigger has an `INVOKES` path equal to the chain in the token. |
| Token introspects | `auth0-people` for the person's token at the first hop, `token-service-delegated-token` for the delegated token at every later hop. |

The chain grows by one gateway per hop, so each gateway of a workflow admits
the same person for a longer path. Percival has no `CAN_TRIGGER` edge to
`wf-customs`: the chain `[customs, concierge]` matches no workflow of his,
and `iag-customs` refuses.

## Setup

### 1. Auth0

The demo uses the tenant and the APIs of `a2a/ibac-demo` and
`a2a/intent-ibac-gateway`: the API `ibac-people` for the people and the API
`ibac-agents` for the gateways.

- Three Machine-to-Machine applications, one per gateway, each authorized for
  `ibac-agents`. Applications the tenant already has for another demo can be
  used.
- The "Console" Regular Web Application, with
  `http://localhost:3300/auth/callback` among its allowed callback URLs and
  `http://localhost:3300/` among its allowed logout URLs.

### 2. Environment and keys

```bash
cp .example.env .env        # fill in AUTH0_DOMAIN and the client ids and secrets
make images
make keys
```

`make keys` writes `token-service/token-service.yaml` and `audit-config.yaml`,
and prints three lines. Two go into this folder's `.env`
(`TOKEN_SERVICE_CLIENT_SECRET`, `AUDIT_WEBHOOK_API_KEY`). The third,
`TOKEN_SERVICE_PUBLIC_JWK`, goes into instant-stack's `.env`.

### 3. The platform project

In `instant-stack/.env`:

```bash
DATASET=delegated-token
AUTH0_ISSUER=https://<tenant>/
AUTH0_SUB_DT_CONCIERGE=<client id of the concierge gateway>@clients
AUTH0_SUB_DT_CUSTOMS=<client id of the customs gateway>@clients
AUTH0_SUB_DT_TRACKING=<client id of the tracking gateway>@clients
TOKEN_SERVICE_PUBLIC_JWK=<the line printed by make keys>
```

Provision the project with instant-stack, then copy its region URL and its
app agent credential into this folder's `.env` (`INDYKITE_BASE_URL`,
`APP_AGENT_CREDENTIALS_TOKEN`).

### 4. Run

```bash
make up
```

Open <http://localhost:3300>, log in as Millicent, and click scene 1.

## Ports

| Service | Host port |
| --- | --- |
| console | 3300 |
| `iag-concierge`, `iag-customs`, `iag-tracking` | 9951, 9952, 9953 (loopback, for inspection) |
| `token-service` | 8502 (loopback, for inspection) |

The agents, the MCP server, the partner service and the bridge are reachable
only inside the compose network. The console shares port 3300 with the
consoles of `ibac-demo`, `cib-sentinel` and `intent-ibac-gateway`, so the
login callback registered in Auth0 for those works here too; run one of them
at a time, or set `CONSOLE_PORT` in `.env`.

## Images

The gateway and the Token Service are the published images, pinned by digest
in `iag-base-docker.yaml` and `docker-compose.yaml`:
[`indykite/agent-gateway`](https://hub.docker.com/r/indykite/agent-gateway/tags)
and
[`indykite/token-service`](https://hub.docker.com/r/indykite/token-service/tags).
`AGENT_GATEWAY_IMAGE` and `TOKEN_SERVICE_IMAGE` in `.env` name another
release; keep both on the same one.

The package is installed from
[PyPI](https://pypi.org/project/indykite-delegated-token/), pinned in
[`fleet/requirements.txt`](fleet/requirements.txt).

## Tests

```bash
make test
make lint
```

The fleet's tests start both agents, the MCP server, the partner service and
three stand-in gateways on loopback ports, and check the chain at every hop
for each scene. The stand-in does what the package depends on: it announces
the extension, refuses a call without a token, and forwards with a token one
gateway longer. No platform and no Docker are needed for them.

## Security notes

- A service of the fleet trusts any `X-IK-Token` it receives. That is safe
  only because nothing but its gateway can reach it: the agents and the MCP
  server publish no host port.
- The page never shows a token. A service reports the claims and a
  fingerprint.
- `ALLOW_HTTP=1` lets the package send the token over plain HTTP inside the
  compose network. Outside a private network the token only goes over https.
- Scene 6 sends a real delegated token to the partner container. It stays
  inside the compose network and expires after five minutes.

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| Every request is 401 at `iag-concierge` | The person's token has another audience than `AUTH0_PEOPLE_AUDIENCE`, or `AUTH0_DOMAIN` does not match the token's issuer. |
| Every request is 403 at `iag-concierge` | whoami did not resolve the person (the `auth0-people` introspect is on another issuer), or the Agent nodes carry other subjects than the gateways' `<client_id>@clients`. Check `AUTH0_SUB_DT_*` and provision again. |
| Scene 1 works, the second hop is 403 for everyone | The platform could not read the delegated token: the `token-service-delegated-token` introspect carries another public key than `token-service.yaml`. Provision again with the `TOKEN_SERVICE_PUBLIC_JWK` of the same `make keys` run. |
| The second hop is 401 with the package on | The gateway does not announce the extension to the agent. `JARVIS_SERVICE_BASE_URL` of the target gateway must be the URL the calling agent is configured with. |
| The chain shows `<client_id>@clients` in place of a gateway name | `CONCIERGE_IDP_CLIENT_ID`, `CUSTOMS_IDP_CLIENT_ID` or `TRACKING_IDP_CLIENT_ID` is missing from `.env`. |
| A policy change does not show at once | A gateway keeps an admission decision for `IAG_AUTHZEN_CACHE_TTL`. |
