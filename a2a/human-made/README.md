# human-made

Proof of human origin for recorded music, as a demo of the IndyKite Agent
Gateway, the Token Service and the Intent Agent.

A creator's identity is checked once. Every master they sign then carries a
mark that points to a signed provenance record: who signed this exact
recording, and when. Anyone can listen to a track and check its file. What
else a person can do with it (read its full metadata, get the evidence pack,
sign it) depends on who they are in the knowledge graph.

Log in as a creator, a distributor or a listener, pick a track, and ask. The
page plays the track, shows the metadata you were given and the fields that
were withheld, and draws why: the people, records, grants
and distributors around the track as a graph, and the path your request took
through the gateways.

A presenter's walkthrough is in [DEMO_SCRIPT.md](DEMO_SCRIPT.md).

## The idea

A check of a file has four outcomes, and hands over evidence, never a
verdict.

| Outcome | Meaning | Tracks |
| --- | --- | --- |
| Verified registered master | The mark is there, the signature checks out, the audio matches. | 8 |
| Registered, but changed | The mark names a signed recording, but this is not that file. | 1 |
| Claim not trusted | There is a mark, but the record behind it was withdrawn. | 1 |
| Nothing found | No mark. That is never proof of anything about the track. | 2 |

A record says who signed which recording and when. It does not say who owns
it or who may release it: that is what the graph and the policies are for.

### The mark is a stand-in

A real mark is inaudible and lives inside the audio. Here it is a short
trailer after the last audio frame, naming the provenance record. Players
ignore it, it travels with the file through a rename or a copy, and a file
without it is just a file. The fingerprint is the SHA-256 of the audio before
the mark. The signature is a real Ed25519 signature over the record. A file
that lost its mark is still found by its fingerprint, when the recording was
signed.

## The people

| Person | Role | In the graph |
| --- | --- | --- |
| Millicent Contextsworth | Music creator | Created six tracks, signed five |
| Cookie Malhotra | Music creator | Created six tracks, signed five; one record was withdrawn |
| Vivienne Boardroom | Distributor, Harbour Music Distribution | Granted six tracks |
| Cornelius Pickleworth | Distributor, Lumen Digital | Granted four tracks |
| Preston Capitalworth | Listener | Can listen to any track, check any file and read public metadata, nothing more |

The five are existing users of the Auth0 tenant. That they made or
distribute these tracks is a fiction of the demo; see [Credits](#credits).

## How rights are decided

Five policies in the platform project, each a path in the graph.

| Policy | Who | What |
| --- | --- | --- |
| `anyone-can-listen` | Every person | Listen to a track |
| `anyone-can-check-track` | Every person | Verify a file, read the public record |
| `person-can-use-track` | The creator, and the people of a distributor the track was licensed to | Read the full metadata, get the evidence pack |
| `creator-can-sign-and-grant` | The creator | Sign the master |
| `person-can-reach-agent` | Per workflow | Admission at each gateway, over the chain of gateways in the token |

Four workflows say which gateways a person may reach, and in which order.

| Workflow | Path | Who |
| --- | --- | --- |
| Check a file | Front Desk, Verifier, Registry | everyone |
| Open a track | Front Desk, Catalogue | everyone |
| Verify at ingest | Front Desk, Verifier, then Registry and Catalogue | distributors |
| Sign and grant | Front Desk, Registry | creators |

Two layers decide, and both ask the platform. A gateway asks whether this
person may reach it over this chain. A service behind it asks whether this
person may do this with this track.

The two give different refusals, and the page tells them apart. A listener
who asks for verification at ingest is stopped by the gateway `iag-catalogue`:
no workflow of theirs reaches the catalogue through the verifier. A
distributor asking for the evidence pack of a track that was not licensed to
them passes every gateway and is refused by the catalogue itself.

## The page

| Part | What it shows |
| --- | --- |
| Who asks | The five people with their role. Log in as one; every request runs as that person. |
| Tracks | The twelve recordings, each with what the graph gives you on it: yours, licensed, or public. Every track can be listened to; the badge is about the rest. |
| Actions | Check the file, open the track, verify at ingest, sign the master. Or ask in your own words. |
| The check | One of the four outcomes, with the record, the signature and the audio match. At ingest, the evidence pack or the reason it was not released. |
| The track | A player, the public metadata, and the private metadata or the list of what was withheld. |
| Provenance and rights in the graph | Nodes and relationships around the track: creator, signed record and its status, distributors and their people, the audience. You are ringed, and the path that gives you the track is highlighted. Below it, what you may do and why. |
| The path of the request | Person, gateways and services of the workflow, as a tree. Grey before you ask; afterwards each gateway shows admitted or its refusal, each service the length of the token chain it received. |
| What the Intent Agent understood | Your words, and the subject, action and resource it read in them. |
| Audit records | What the gateways, the Token Service and the Intent Agent wrote, as it arrives. |

The people, the tracks and both graphs are read from the knowledge graph with
seven knowledge queries, and re-read every few seconds. When the graph cannot
be read the page shows `console/data/graph.json`, which the dataset builder
writes from the same data, and says so.

The metadata of a track is read from the graph too: every Track node carries
it as properties, public and private, and the catalogue reads them with two
more knowledge queries. Which of them a person is given is still decided by
the policies. The track card says where its metadata came from.

The ticks under the first graph are worked out by the page from the graph
data. The real decisions are made by the gateways and the MCP servers, which
ask the platform; the page shows their answers in the cards and in the path.

## What runs

| Container | What it is |
| --- | --- |
| `console` | The web page and its backend. It logs the person in at Auth0 and sends each request to `iag-front-desk`. |
| `agent-front-desk`, `agent-verifier` | The two A2A agents. |
| `catalogue-mcp`, `registry-mcp` | The two MCP servers. |
| `iag-front-desk`, `iag-verifier`, `iag-catalogue`, `iag-registry` | One IndyKite Agent Gateway in front of each of the four. |
| `token-service` | The IndyKite Token Service: issues the delegated token at every hop (token exchange). |
| `intent-agent`, `redis` | The IndyKite Intent Agent and its cache (compose profile `intent`). |
| `auth0-bridge` | Keeps the gateways' own Auth0 tokens and answers introspection for the Intent Agent. |

At each hop the gateway validates the token the call carries, exchanges it
at the Token Service for a new delegated token with itself added to the
chain, asks the platform who the caller is, and asks the platform whether
this person may reach it over this chain. The agents never hold the person's
own token.

The entry gateway, `iag-front-desk`, also runs the intent check. It asks the
Intent Agent what the person's prompt means, in the vocabulary of the
project's policies, and compares the answer with what each skill of the
Front Desk's card is for. A prompt no skill covers is refused there; an
accepted one travels on with the intent written into the delegated token.

### The bridge and the gateways' tokens

Each gateway acts under its own Auth0 Machine-to-Machine application. Auth0
issues a new token on every client-credentials grant and the tenant counts
them. The gateways therefore get their tokens through `auth0-bridge`, which
forwards the grant and keeps the issued token until it is about to expire: a
gateway that restarts gets the same token back, and Auth0 issues one token
per gateway and audience per token lifetime. Restarting the bridge itself
forgets them all.

## The fleet

Two A2A agents and two MCP servers, one image, in [`fleet/`](fleet/). Each
sits behind its own Agent Gateway. No model: a request names its action, so
every run takes the same path.

| Service | File | What it does |
| --- | --- | --- |
| Front Desk agent | `front_desk.py` | The entry point. Hands a request to the service that can answer it. |
| Verifier agent | `verifier.py` | Reads a file's mark and fingerprint, asks the registry for the record, and says what the check found. At ingest it adds the catalogue's evidence pack. |
| Catalogue MCP server | `catalogue_mcp.py` | Metadata and audio. Public metadata and a ticket to listen for everyone; private metadata and the evidence pack only where the platform allows. |
| Registry MCP server | `registry_mcp.py` | The provenance records. Anyone may read one; only the creator may sign a master. |

The services decide nothing about rights themselves. For the person the
delegated token names they ask the platform, one question per action
(`fleet/authz.py`), and the answer comes from the graph and the policies. The
token is carried from gateway to gateway by the
[`indykite-delegated-token`](https://pypi.org/project/indykite-delegated-token/)
package.

A service believes the person a delegated token names only after checking
the token itself (`fleet/tokens.py`): its signature against the Token
Service's keys, its issuer, its audience and its expiry. A call that reaches
a service past its gateway with a token of its own making is answered 401.

The audio never passes through an agent. The catalogue gives a short-lived
ticket to listen, after asking the platform, and the console redeems it at
the catalogue.

## The data

| Path | What it is |
| --- | --- |
| `tools/selection.json` | The twelve tracks of the demo, the five people, the two distributors, and what a check of each file will find. |
| `tools/build_dataset.py` | Builds everything below from the Free Music Archive dataset. |
| `catalogue/tracks.json` | The metadata of each track as the builder wrote it: public, from the dataset, and private, made up for the demo. The same values are on the Track nodes; the catalogue reads this file only when the graph cannot be read. |
| `registry/records.json` | The provenance records: signer, date, fingerprint, signature and public key. The registry serves them from this file; the graph holds each record's signer, track and status. |
| `console/data/graph.json` | The graph as the console draws it, for when the platform cannot be read. |
| `media/` | The audio with the mark appended. Not in git; built by `make media`. |
| `../../instant-stack/data/human-made/` | The platform dataset: nodes, relationships, policies, token introspects and the console's read queries. |

`make media` marks the twelve tracks with the records already in
`registry/records.json`. `tools/build_dataset.py --keep-records` rewrites the
catalogue, the console's graph file and the platform dataset without signing
again. Without either option it signs again with new keys.

## Setup

You need Docker with Compose, an Auth0 tenant, an IndyKite organization, a
Gemini API key for the Intent Agent, the Free Music Archive dataset
(`fma_small` and `fma_metadata`), and the `instant-stack` app of this
repository to provision the project with.

### 1. Auth0

The demo uses the tenant and the APIs of the sibling demos: `ibac-people` for
the people, `ibac-agents` for the gateways, `intent_agent` for the call to
the Intent Agent.

- Four Machine-to-Machine applications, one per gateway, each authorized for
  `ibac-agents`; the front desk's also for `intent_agent`. Applications the
  tenant already has for another demo can be used.
- One Machine-to-Machine application for the Intent Agent's introspection,
  authorized for `ibac-agents`.
- The "Console" Regular Web Application, with
  `http://localhost:3300/auth/callback` among its allowed callback URLs.

### 2. Audio, environment and keys

```bash
make media                  # marks the twelve tracks from ~/Downloads/fma_small
cp .example.env .env        # fill in AUTH0_DOMAIN and the client ids and secrets
make images
make keys
```

`make media` reads the dataset from `~/Downloads`; set `FMA_SMALL` and
`FMA_METADATA` when it is elsewhere.

`make keys` writes `token-service/token-service.yaml` and `audit-config.yaml`
and prints four lines. Three go into this folder's `.env`
(`TOKEN_SERVICE_CLIENT_SECRET`, `AUDIT_WEBHOOK_API_KEY`, `STREAM_TICKET_KEY`).
The fourth, `TOKEN_SERVICE_PUBLIC_JWK`, goes into instant-stack's `.env`. Run
it once only: new keys would no longer match the provisioned public key.

### 3. The platform project

In `instant-stack/.env`:

```bash
DATASET=human-made
AUTH0_ISSUER=https://<tenant>/
AUTH0_SUB_HM_FRONT_DESK=<client id of the front desk gateway>@clients
AUTH0_SUB_HM_VERIFIER=<client id of the verifier gateway>@clients
AUTH0_SUB_HM_CATALOGUE=<client id of the catalogue gateway>@clients
AUTH0_SUB_HM_REGISTRY=<client id of the registry gateway>@clients
TOKEN_SERVICE_PUBLIC_JWK=<the line printed by make keys>
```

Provision the project, then copy from instant-stack's `.env` into this
folder's: the region URL as `INDYKITE_BASE_URL`, `APP_TOKEN` as
`APP_AGENT_CREDENTIALS_TOKEN`, and the nine query ids:

| This folder's `.env` | instant-stack | Read by |
| --- | --- | --- |
| `PEOPLE_QUERY_ID` | `CIQ_QUERY_ID_1` | console |
| `EMPLOYMENT_QUERY_ID` | `CIQ_QUERY_ID_2` | console |
| `CREATIONS_QUERY_ID` | `CIQ_QUERY_ID_3` | console |
| `LICENCES_QUERY_ID` | `CIQ_QUERY_ID_4` | console and catalogue |
| `RECORDS_QUERY_ID` | `CIQ_QUERY_ID_5` | console |
| `TRIGGER_EDGES_QUERY_ID` | `CIQ_QUERY_ID_6` | console |
| `WORKFLOW_PATHS_QUERY_ID` | `CIQ_QUERY_ID_7` | console |
| `TRACKS_QUERY_ID` | `CIQ_QUERY_ID_8` | catalogue |
| `TRACK_PRIVATE_QUERY_ID` | `CIQ_QUERY_ID_9` | catalogue |

### 4. Run

```bash
make up
```

Open <http://localhost:3300>, log in as Millicent, pick "Night Owl" and
check the file. Then log in as Preston and open the same track.

After a change: `make images`, then `docker compose up -d --force-recreate`.
For the console alone, `docker compose build console` and
`docker compose up -d --no-deps console`.

To run without the Intent Agent, empty `COMPOSE_PROFILES` and set
`IBAC_ENABLED=false` in `.env`. Everything else works the same; the card
"What the Intent Agent understood" then stays empty.

### Ports

| Service | Host port |
| --- | --- |
| console | 3300 (shared with the sibling demos' consoles: run one at a time) |
| `iag-front-desk`, `iag-verifier`, `iag-catalogue`, `iag-registry` | 9961 to 9964 (loopback) |
| `token-service` | 8602 (loopback) |

## Tests

```bash
make test
make lint
```

The fleet's tests start the four services and four stand-in gateways on
loopback ports, and ask as each of the five people. The stand-in for the
platform works the four track policies out from the dataset's
relationships, so the tests fail when the dataset and the fleet disagree.
The console's tests check, among other things, that its shipped graph file
says what the dataset says. None of them needs the platform or Docker; the
fleet's need `media/` built.

## What the demo does not do

- **The mark and the identity check are simulated.** No audio is watermarked
  and nobody's identity was verified.
- **Signing is kept in memory.** A record signed on the page is lost when the
  registry restarts, the file on disk is not re-marked, and the graph is not
  updated: the new record is found by the file's fingerprint. A file that
  already carries a mark is not signed again: the track whose record was
  withdrawn needs a new master.
- **Granting a track to a distributor is not built.** Grants are what the
  dataset says.
- **The clips are 30 seconds long,** as the dataset ships them.

## Troubleshooting

| Symptom | Likely cause |
| --- | --- |
| Every request is 401 at `iag-front-desk` | The person's token has another audience than `AUTH0_PEOPLE_AUDIENCE`, or `AUTH0_DOMAIN` does not match the token's issuer. |
| Every request is 403 at `iag-front-desk` | whoami did not resolve the person, or the Agent nodes carry other subjects than the gateways' `<client_id>@clients`. Check `AUTH0_SUB_HM_*` and provision again. |
| The first hop works, later ones are 403 for everyone | The platform could not read the delegated token: the `token-service-human-made` introspect carries another public key than `token-service.yaml`. |
| "The gateway could not tell what you are asking for" | The Intent Agent found no intent in the words. Use an action button, or name what you want to do with the track. |
| Every prompt fails at the intent step | `GEMINI_API_KEY` or the `INTENT_INTROSPECT_*` client is missing, or the front desk's application is not authorized for `intent_agent`. |
| A track opens with public metadata only for its creator, or without a player | The MCP servers could not ask the platform, or the `anyone-can-listen` policy is not provisioned. Check `INDYKITE_BASE_URL` and `APP_AGENT_CREDENTIALS_TOKEN`, and provision again. A failed question counts as a no. |
| The player does not play | The ticket expired (two minutes), or `STREAM_TICKET_KEY` is missing. Open the track again. |
| "There is no such file to check" | `media/` is empty: run `make media`. |
| The track card says the metadata came from the catalogue's own file | `TRACKS_QUERY_ID`, `TRACK_PRIVATE_QUERY_ID` or `LICENCES_QUERY_ID` is missing from `.env`, or the Track nodes were ingested before they carried the metadata: provision again. |
| The page says "Not read from the graph" | The reason follows in brackets: the query ids are missing from `.env`, the credential is refused, or the project has no Person node yet. |
| A gateway name shows as `<client_id>@clients` | The matching `*_IDP_CLIENT_ID` is missing from `.env`. |

## Credits

The music belongs to its artists and is used under the Creative Commons
licence each chose. Titles and artists are shown as the Free Music Archive
dataset credits them; see [CREDITS.md](CREDITS.md). The audio is not in this
repository.
