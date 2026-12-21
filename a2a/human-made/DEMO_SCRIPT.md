# Demo script

A walkthrough for presenting the app: who to log in as, what to click, what
the page should show, and what to say. About fifteen minutes.

The story in one line: a record proves who signed a recording; the graph
decides what each person may do with it; the gateways carry the person's
identity to every agent that needs to ask.

## Before you start

- The stack is up (`make up`), the other demos are stopped (they share port
  3300), and the two dots at the top right of the page are green.
- You know the Auth0 password of each of the five people.
- Reload the page with a hard refresh, so the browser has the current
  scripts.
- If the intent check is on, the first prompt can take a few seconds: the
  Intent Agent reads the project's policies once and keeps them.

The tracks used below:

| Track | Created by | A check finds | Licensed to |
| --- | --- | --- | --- |
| Night Owl | Millicent | Verified registered master | Harbour |
| Adventure, Darling | Millicent | Verified registered master | Harbour and Lumen |
| Graceland Cemetery | Millicent | Registered, but changed | Harbour |
| Snow Wave | Millicent | Nothing found (not signed yet) | nobody |
| Quasi Motion | Cookie | Verified registered master | nobody |
| Epic Dub | Cookie | Claim not trusted | Lumen |

## Scene 1: anyone can check a file (Preston, a listener)

> **Say:** "Preston is nobody in particular. He found a file and wants to
> know whether a real person stands behind it. Checking is free and open to
> everyone."

- **1.** Log in as **Preston**. His badge on every track reads *public*.
- **2.** Pick **Night Owl**, click **Check the file**.
    - *The check* shows **Verified registered master**: signed by Millicent,
      signature valid, the audio matches, found by its mark.
    - *The path of the request* turns green through three gateways. Point at
      the token chain growing by one gateway at each service.
- **3.** Read the two boxes under the facts aloud.

> **Say:** "This is evidence, not a verdict. It says a verified person
> signed this exact recording on this date. It does not say who owns it or
> who may release it. That is a different question, and it has a different
> answer for each person."

- **4.** Still as Preston, click **Open the track**.
    - A player appears: press play. Anyone can listen.
    - *The track* shows the public metadata. Under *Private metadata* every
      field reads *withheld*.
    - *Provenance and rights in the graph*: Preston is ringed at the bottom
      right. The only path from him to the track runs through *Everyone*,
      in amber. Below, listening and checking have a tick; the three other
      rights have a cross.

> **Say:** "He can hear it, and he can see that there is more that is not
> for him. The page did not decide that. The catalogue asked the platform, and the
> platform read it off this graph."

## Scene 2: the four answers of a check (still Preston)

- **5.** Pick **Graceland Cemetery**, check the file: **Registered, but changed**.

> **Say:** "The mark still names the signed recording, but the audio is not
> the one that was signed. An edit, a remaster, a cut. The file does not
> become someone else's; it just is not the master."

- **6.** Pick **Epic Dub**, check the file: **Claim not trusted**. In the graph,
  the record's status node is red: *revoked*.
- **7.** Pick **Snow Wave**, check the file: **Nothing found**.

> **Say:** "No mark is never proof that a machine made it. It is simply a
> file without proof. We will come back to this one."

## Scene 3: the creator (Millicent)

- **8.** Log in as **Millicent**. Six tracks are badged *yours*.
- **9.** Pick **Night Owl**, click **Open the track**.
    - *Private metadata* is filled in: the royalty split, the rights
      contact, who it was licensed to.
    - In the graph the edge **CREATED** from her to the track is green, and
      all six rights have a tick.
- **10.** Pick **Quasi Motion**, which is Cookie's, and open it: she can
  listen, and gets the public metadata only.

> **Say:** "Being a creator is not a role with privileges. It is an edge in
> the graph, from this person to this track. On someone else's track she is
> a listener like Preston."

- **11.** Pick **Snow Wave** and click **Sign the master**. The banner says the
  master is signed and registered.
- **12.** Click **Check the file**: **Verified registered master**, and *Found by*
  reads *its fingerprint*.

> **Say:** "She signed it a moment ago. The file on disk carries no mark
> yet, and it is still recognised, by the fingerprint of the audio. That is
> the second layer: the mark can be stripped, the recording stays the
> recording."

## Scene 4: verification at ingest (Vivienne, Harbour Music Distribution)

> **Say:** "Distributors are the ones who pay for this. A release arrives,
> and before it goes anywhere they want the evidence on file."

- **13.** Log in as **Vivienne**. Six tracks are badged *licensed*.
- **14.** Pick **Night Owl**, click **Verify at ingest**.
    - *The check* is verified, and below it the **Evidence pack**: the file's
      size and mark, and the private metadata.
    - *The path of the request* is a tree: the Verifier asked the registry
      and the catalogue. Both branches are green.
    - In the graph, her path is green: **WORKS_FOR** Harbour, **LICENSED**
      the track.
- **15.** Pick **Quasi Motion**, click **Verify at ingest**.
    - The check is still verified: anyone may check.
    - The evidence pack was **not released**. The catalogue branch of the
      path is amber: *not allowed for you*.

> **Say:** "Same person, same button, same agents, same token going through
> the same gateways. The difference is one missing edge: nobody granted
> Harbour this track. The gateway let the call through; the catalogue asked
> the platform about this track and this person, and got a no."

- **16.** Pick **Graceland Cemetery**, verify at ingest: *Registered, but
  changed*, with the evidence pack.

> **Say:** "The system does not block the release. It hands the distributor
> the fact that this is not the signed master, and leaves the decision with
> them."

## Scene 5: two distributors, one track (Cornelius, Lumen Digital)

- **17.** Log in as **Cornelius**. Open **Night Owl**: he can listen, with
  public metadata only. In the graph, Lumen's edge to the track is dotted:
  *not licensed*.
- **18.** Open **Adventure, Darling**: the private metadata is there. Both
  distributors have a solid **LICENSED** edge.

> **Say:** "Nothing was configured per distributor. The creator granted the
> track, that became an edge, and every agent in the chain honours it
> because each one asks."

## Scene 6: the gateway says no (Preston again)

- **19.** Log in as **Preston**, pick **Night Owl**, click **Verify at ingest**.
    - The check is verified.
    - In the path, the gateway **iag-catalogue** is red with *HTTP 403*, and
      the catalogue behind it reads *not reached*.

> **Say:** "This refusal is a different kind. For Vivienne the catalogue was
> reached and said no about one track. Here the gateway in front of it
> refused the call outright: no workflow lets a listener reach the catalogue
> through the verifier. Two layers, both answered from the same graph."

- **20.** Click **Sign the master**: refused at **iag-registry** in the same way.

## Scene 7: asking in your own words (any person)

Only with the intent check on.

- **21.** In the box under the buttons, type `Who signed this recording?` and
  press **Ask**.
    - *What the Intent Agent understood* shows the words and what was read
      in them: a person, an action, a track.
    - The request then runs like a check.
- **22.** Type something the desk is not for, such as `What is the weather in
  Oslo?`.
    - The banner turns amber: the gateway could not tell what is being asked
      for. Nothing behind the first gateway was called; the path shows only
      the entry gateway.

> **Say:** "Before any agent runs, the gateway asks what the person is
> trying to do, in the vocabulary of the policies. A request the desk is not
> for stops at the door."

What the model reads in a sentence can vary from one run to the next. If a
prompt is not understood, use the buttons: they send a fixed sentence for
each action.

## Scene 8: what happened underneath (any request)

- **23.** Scroll to *The path of the request* and read one row of the list under
  the drawing: the chain is the person, then every gateway the call went
  through.

> **Say:** "The agents never held the person's login token. At each gateway
> the Token Service issued a new, short-lived token that says who the
> request is for and which agents it passed. That is what lets the catalogue
> ask the platform about Vivienne, three hops away from her browser."

- **24.** Scroll to *Audit records*. Expand one from a gateway and one from the
  Token Service.

> **Say:** "Every admission, every exchange, every intent is written down
> where it happened, and arrives here as it happens."

## Closing

> **Say:** "Three things, each doing one job. The record proves who signed
> the recording. The graph says who may do what with it, as relationships
> anyone can read. And the gateways carry the person's identity to every
> agent, so each of them can ask instead of assume."

## If something goes differently

| What you see | What to do |
| --- | --- |
| A check says the file does not exist | `media/` is empty: run `make media`, then check again. |
| Scene 3, step 12 says *Nothing found* | The registry was restarted after the signing: signed records are kept in memory. Sign again. |
| Snow Wave is already verified at the start | It was signed in an earlier run and the registry has not restarted since. Skip step 7, or restart `registry-mcp`. |
| A prompt in scene 7 is refused or misread | Use the action buttons. The Intent Agent's reading depends on the model. |
| Everything is refused with 401 | The login expired: log in again. |
| The page says "Not read from the graph" | The graphs are drawn from the shipped file. The demo still works; see the README's troubleshooting table. |
