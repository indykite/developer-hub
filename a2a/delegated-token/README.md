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

## The idea in one picture

A delegated token says two things: who the workflow runs for (`sub`, the
person) and which gateways the request went through (the `act` chain). Every
gateway on the way issues a new one, with itself added to the chain. The
agents never see the person's own token.

```text
person ──Auth0 login──▶ access token (aud ibac-people)
console ──A2A · Bearer = the person's token──▶ iag-concierge ──▶ Freight Concierge
                                                │ X-IK-Token  chain: [concierge]
   route track     Freight Concierge ──▶ iag-tracking ──▶ Tracking MCP server
                                                │ X-IK-Token  chain: [concierge, tracking]
   route customs   Freight Concierge ──▶ iag-customs ──▶ Customs Agent
                                                │ X-IK-Token  chain: [concierge, customs]
                   Customs Agent ──▶ iag-tracking ──▶ Tracking MCP server
                                                │ X-IK-Token  chain: [concierge, customs, tracking]
   route rates     Freight Concierge ──▶ Partner rates service   (no gateway, no token)
```

The chains are written in travel order, as the page shows them. Inside the
token the newest gateway comes first.

## What runs

Ten containers, started together by `make up`.

| Container | What it is |
| --- | --- |
| `console` | The web page and its backend. It logs the person in at Auth0 and sends each request to `iag-concierge`. |
| `agent-concierge` | The Freight Concierge, the entry agent. It hands a request to the tracking server, the Customs Agent or the partner service. |
| `agent-customs` | The Customs Agent. It asks the tracking server. |
| `tracking-mcp` | The tracking MCP server: shipment and customs status. The last hop of both workflows. |
| `partner-rates` | A partner's rates service with no gateway in front of it. It stands for any third party. |
| `iag-concierge`, `iag-customs`, `iag-tracking` | One IndyKite Agent Gateway in front of each agent and of the MCP server. |
| `token-service` | The IndyKite Token Service. It issues the delegated tokens the gateways ask for. |
| `auth0-bridge` | Keeps the gateways' own Auth0 tokens, so a restart costs no new token. |

The agents have no model. A request names its route, so every run of a scene
takes the same path and gives the same result.

At each hop the gateway does four things, and sends audit records of what
it decided to the console:

1. **Validates the token** the call carries: the person's Auth0 token at the
   first hop, the delegated token at every later hop.
2. **Exchanges it** at the Token Service for a new delegated token, with
   itself added to the chain.
3. **Asks the platform who the caller is** (whoami): the person's node in the
   graph.
4. **Asks the platform for admission**: may this person reach this gateway
   over this chain? Then it forwards the call with the new token in
   `X-IK-Token`.

The package's part is between two gateways: the agent that received the token
from one has to send it to the next.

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

## The page

The left column is what you set, the right column is what happened.

| Part | What it is for |
| --- | --- |
| Who asks | The people of the freight desk, with what each may use. Log in as one of them; every request runs as that person. |
| Scene | The eight scenes above. A click sets the switches and sends the request. Scene 7 asks you to log in as Percival first, then runs by itself. |
| Switches | Build your own request: the route, the shipment, which agent makes its call without the package, and what the console sends (your token, a token with a broken signature, or nothing). |
| Result banner | One sentence: how far the token went and where it stopped, with the agent's answer. |
| The scene | The use case in words, and two drawings (see below). |
| The hops | One row per call: who called whom, through which gateway, with or without the package, and the token that arrived, as its chain and claims. |
| The code that decides | The call for the selected route, with the package and without it. |
| Audit records | What the gateways and the Token Service wrote, as it arrives. |

The two drawings of "The scene":

- **The path of the request.** Person, gateways and services from left to
  right. Grey before a request is sent; afterwards each part shows what
  happened there: admitted or the HTTP status at a gateway, the length of the
  chain at a service, a dashed line for a call made without the package.
- **What the graph allows.** The logged-in person, the workflows they can
  trigger, and the gateways each workflow invokes. Below it, the question
  each gateway on the route asks the platform, and the answer.

The people and the second drawing are read from the knowledge graph, with
three knowledge queries the console runs as the application. Give Percival a
`CAN_TRIGGER` edge to `wf-customs` in the graph and the page shows it within
seconds; scene 7 then succeeds once the gateways' own cache has expired
(`IAG_AUTHZEN_CACHE_TTL`). When the graph cannot be read, the page shows the
file shipped with the console and says why.

The page never shows a token itself: a service reports the claims and a
fingerprint.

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
| `fleet/` | One image, four containers: the Freight Concierge and the Customs Agent (`agent.py`), the tracking MCP server (`tracking_mcp.py`) and the partner service (`partner.py`). No model: a request names its route. Tests in `fleet/tests`, their rig in `fleet/testing`. |
| `console/` | The web console (FastAPI and a static page): Auth0 login, the request to the entry gateway, the hop lane (`app/lane.py`), the people and workflows read from the graph (`app/graph.py`), the audit webhook and stream. Tests in `console/tests`. |
| `auth0_bridge/` | The token endpoint the gateways get their own tokens from. It keeps each token until it is about to expire. Copied from `a2a/ibac-demo`. |
| `token-service/` | The template of the Token Service configuration. |
| `iag-base-docker.yaml` | The settings the three gateways share. |
| `../../instant-stack/data/delegated-token/` | The dataset: four people, three Agent nodes, two workflows, one admission policy, two token introspects, three knowledge queries for the console. |

## The dataset

| Kind | Content |
| --- | --- |
| `Person` | Millicent and Vivienne (both workflows), Percival (tracking only), Preston (nothing). Their `external_id` is their Auth0 subject. |
| `Agent` | One node per gateway. Its `external_id` is the subject of the gateway's own Auth0 token, `<client_id>@clients`. |
| `Workflow` | `wf-track`: concierge, then tracking. `wf-customs`: concierge, then customs, then tracking. |
| Policy | `person-can-reach-agent`: a person may reach a gateway when a workflow they can trigger has an `INVOKES` path equal to the chain in the token. |
| Token introspects | `auth0-people` for the person's token at the first hop, `token-service-delegated-token` for the delegated token at every later hop. |
| Knowledge queries | `get-people`, `get-trigger-edges` and `get-workflow-paths`, each with a read policy whose subject is the application. The console draws the people and the workflows from them. |

The chain grows by one gateway per hop, so each gateway of a workflow admits
the same person for a longer path. Percival has no `CAN_TRIGGER` edge to
`wf-customs`: the chain `[concierge, customs]` matches no workflow of his,
and `iag-customs` refuses.

## Setup

You need Docker with Compose, an Auth0 tenant, an IndyKite organization and
the `instant-stack` app of this repository to provision the project with.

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

The order matters: `make keys` runs in the console image and reads
`AUTH0_DOMAIN` from `.env`. Run it once only. A second run would make new
keys, which no longer match the public key provisioned in step 3.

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

Provision the project with instant-stack, then copy from its output into this
folder's `.env`:

| This folder's `.env` | instant-stack |
| --- | --- |
| `INDYKITE_BASE_URL` | the region URL (`URL_ENDPOINTS`) |
| `APP_AGENT_CREDENTIALS_TOKEN` | `APP_TOKEN` |
| `PEOPLE_QUERY_ID` | `CIQ_QUERY_ID_1` |
| `TRIGGER_EDGES_QUERY_ID` | `CIQ_QUERY_ID_2` |
| `WORKFLOW_PATHS_QUERY_ID` | `CIQ_QUERY_ID_3` |

The three query ids are optional: without them the console shows the people
and the workflows from `console/data/people.json`, a copy of the dataset.

### 4. Run

```bash
make up
```

Open <http://localhost:3300>, log in as Millicent, and click scene 1.

### After a change

```bash
make images
docker compose up -d --force-recreate
```

For a change in the console only, `docker compose build console` and
`docker compose up -d --no-deps console` are enough. Recreating
`auth0-bridge` makes it forget the gateways' tokens; each gateway then asks
Auth0 for a new one.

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
for every scene but scene 7. The stand-in does what the package depends on:
it announces the extension, refuses a call without a token, and forwards with
a token one gateway longer. It has no policy, so the 403 of scene 7 needs the
real gateways and the platform. No platform and no Docker are needed for the
tests.

## Security notes

- A service of the fleet trusts any `X-IK-Token` it receives. That is safe
  only because nothing but its gateway can reach it: the agents and the MCP
  server publish no host port.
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
| The page says "Not read from the graph" | The reason follows in brackets: the three query ids are missing from `.env`, the app agent credential is refused, or the project has no Person node yet. |
