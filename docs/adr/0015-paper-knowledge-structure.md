# ADR-0015: The paper knowledge structure: field sections, linked claims, prerequisites

Status: **Accepted in part** (owner, 2026-12-11: questions 1, 3 and 4 decided; question 2 sent back for a better strategy, proposed below). Was Proposed (2026-12-11). **Increment 1 (skeleton, with a Mapa view of the sections) and increment 2 (OP5 call 1) built 2026-12-11**: both hold under every answer to the open questions (the owner's words already require sections). Prerequisite background sections, claim links and the graph walk for KGQ wait for the answers. Drafted after the owner said the structure they asked for was never built:

> "the structure I gave you implies more than simple RAG it creates a graph with different linkage and the previous requirements section makes it obbligatory to add sections and that the LLM (for QA and retrieving) are just tools that work on top but apparently the structure was never built"

This ADR amends ADR-0012. It changes what ADR-0013's evidence pack is drawn from. Nothing is built until the owner answers the questions at the end.

## Context

**The owner's structure** comes from:
- the ADR-0006 output fields: authors, keywords, prerequisite topics, main topic, methodology / results / conclusions, preprint and retraction status;
- the owner's messages of 2026-12-07:
  - "a Graph for Rag based on the fields per sections I gave you initially";
  - "not about searching and doing retrieval but about being able to understand what the content contributes to the knowledge space and … what knowledge it assumes";
  - "all fields knowledge should be either searchable or contained … combined into one knowledge place".

**What exists (verified 2026-12-11 by reading the code):**

| Owner's field | Where it lives today | In the graph? |
|---|---|---|
| Authors, keywords, journal, year | OP3 `articles` cache | No |
| Status (retraction, preprint, EoC) | OP12 `status_checks` | No |
| Main topic | `Summary.mainTopic`: in the contract, but **nothing produces it** (OP5 call 1, abstract + introduction, was never built) | Only the OpenAlex topic path |
| Prerequisite topics | `Summary.prerequisiteTopics`: in the contract, **nothing produces it** | Only `assumed` sentences found by cue words |
| Methodology, results, conclusions | `summaries` (OP5V), as three slots with verified quotes | No |
| Contribution, gap, limitation | KG1 nodes: single sentences found by cue words | Yes, but as loose sentences |
| Cites, cited by, related | KG1, from OpenAlex IDs | Yes |

KG1 is a star around each paper: paper → tagged sentences, and paper → OpenAlex works. It has:
- no section nodes;
- no links between pieces of content (this method → this result → this conclusion → this topic);
- no prerequisite concepts;
- no background content that explains them.

KGQ therefore answers by searching sentences, not by walking a structure. The gold-v0 recall work (41.8% → 87.3%) improved that search. It does not supply the missing structure.

## Proposed structure

```mermaid
flowchart LR
  P["Paper"] -->|"HAS_SECTION"| MT["Main topic"]
  P -->|"HAS_SECTION"| PR["Prerequisites"]
  P -->|"HAS_SECTION"| ME["Methodology"]
  P -->|"HAS_SECTION"| RE["Results"]
  P -->|"HAS_SECTION"| CO["Conclusions"]
  P -->|"BY"| AU["Author"]
  P -->|"TAGGED"| KW["Keyword"]
  P -->|"HAS_STATUS"| ST["Status check"]
  ME -->|"HAS_CLAIM"| C1["Claim + verbatim quote"]
  RE -->|"HAS_CLAIM"| C2["Claim + verbatim quote"]
  CO -->|"HAS_CLAIM"| C3["Claim + verbatim quote"]
  C1 -->|"PRODUCES"| C2
  C2 -->|"SUPPORTS"| C3
  C3 -->|"CONTRIBUTES_TO"| T["Topic (shared)"]
  C3 -->|"FILLS"| G["Gap (author's sentence)"]
  PR -->|"ASSUMES"| K["Prerequisite concept (shared)"]
  K -->|"EXPLAINED_BY"| B["Background section: not from the paper"]
  K -->|"PART_OF"| T
  MT -->|"IS"| T
  P -->|"CITES"| W["Work"] -->|"ABOUT"| T
```

- **Section nodes.** Each paper gets the owner's five sections as nodes. Each section holds its Spanish text and its claims.
- **Claims.** A claim is one statement with its verbatim quote, checked by OP5V. That guarantee stays.
- **Shared nodes.** Topics, prerequisite concepts, authors, keywords and works are shared across papers. So the student's whole library is one knowledge place, and the existing `CONNECTIONS` question extends to topics and prerequisites.
- **Links** carry where they came from: `paper` (a quote), `landscape` (OpenAlex ID), `ai_proposed` (the model linked two verified claims), or `background`.
- **Prerequisites** become concepts. Each concept gets a background section that explains it. That section is labelled "conocimiento previo, no proviene del artículo" (rule 10) and never shows as a fact of the paper. This is the "obligatory sections" the owner described.
- **The LLM is a tool on top**, in two roles:
  - **builder**: one section per call, as rule 7 already allows. It writes claims and proposes links between claims that already exist;
  - **question answering**: KGQ walks the graph (question → sections → claims → linked claims, prerequisites, topics) to build its evidence pack, instead of searching sentences.

## Options

| Option | How it works | Upside | Cost | What gets hard |
|---|---|---|---|---|
| **A. Skeleton without the LLM, links with it** | Deterministic build: paper, sections, claims from the verified Summary, authors, keywords, status, topics, works. When AI is on, the LLM adds main topic, prerequisites, background sections and claim links, all labelled | Works with AI off (ADR-0008 default). Every node without the LLM is already verified. The LLM part can be switched off without losing the structure | With AI off: no links, no prerequisites, and sections hold only the stub's quotes | Two build stages; the panel must show what is missing |
| B. LLM builds everything | One build pass per paper through OP5 (four section calls plus a link call) | Full structure on every paper | Every paper needs AI on, against the ADR-0008 gate. 5+ calls per paper; free-tier limits | Nothing works with AI off |
| C. Deterministic only (extend KG1's rules) | Cue rules for main topic and prerequisites; links by shared numbers and terms between sentences | No LLM, no gate | Rule-made links and prerequisites will be thin and often wrong | Hits the ceiling the gold set already showed for cue rules |

## Recommendation (draft)

> Superseded for the structure: the owner chose **B** (question 3, 2026-12-11). The structure requires AI; the rule-based KG1 graph stays for AI off.

**A.** It is the only option that keeps working with AI off, which ADR-0008 makes the default, while still allowing the full structure when AI is on.
- Its deterministic half reuses stores that already exist (OP3, OP12, OP5V summaries, KG1). Only `graph/build.py` gains writes (rule 4).
- **What would change this:**
  - if the ADR-0008 blind test passes and AI becomes the default, B becomes acceptable;
  - if links proposed by the LLM fail a gold check (fewer than 80% of a sample judged right by the physician), drop links and keep only sections and prerequisites.

## Rules touched

- **Rule 7:** the builder stays within "one section per call".
  - The background-section call is new: it sends **only the concept's name**, no page text.
  - The link call sends **only claims that already passed OP5V**, from one paper.
  - Both need a sentence added to rule 7 **[owner]**.
- **Rule 10:** background sections and AI-proposed links are labelled. Nothing rates the paper.
- **Rule 4:** `kg_*` tables stay written only by `graph/build.py`; it reads `summaries`, `articles` and `status_checks`.
- **Rule 1:** prerequisite lookups in OpenAlex go by ID only (topics and keywords already on the paper's record). **[verify]** whether OpenAlex topic records carry a description usable as background.

## Consequences

Good:
- The structure the owner asked for exists.
- KGQ answers from linked sections and prerequisites instead of loose sentences.
- The main topic and prerequisite topics fields are finally produced.

Bad:
- A breaking change to the graph schema: migration 6, and every paper is rebuilt.
- More LLM calls per paper with AI on.
- AI-proposed links are inferences. They need their own label and their own check.

## Increments (each deployable and reversible)

1. **Skeleton, no LLM** (migration 6):
   - section, claim, author, keyword and status nodes, built from existing stores; the Mapa shows sections;
   - tests first.
   - Rollback: migration down, KG1 unchanged.
2. **OP5 call 1** (abstract + introduction → main topic, prerequisite topics), behind the AI switch:
   - fills the two fields that are missing today, then the Prerequisites section and its concept nodes.
3. **Background sections** for prerequisite concepts, labelled. Owner chooses the source (question 2).
4. **Claim links** (PRODUCES, SUPPORTS, CONTRIBUTES_TO, FILLS), proposed by the LLM over verified claims, labelled; checked by the physician on a sample.
5. **KGQ over the structure:**
   - the pack is built by walking the graph;
   - measured on the gold set after the QFB lead and physician approve it, against today's 87.3% recall.

## Owner's answers (2026-12-11)

1. **Yes:** each prerequisite concept gets its own background section.
2. **Not decided.** The owner: "This is not an easy one cause you need to understand the knowledge underneath, need a better strategy." Proposal below.
3. **B for the structure: it requires AI.** Built the same day: the section structure (sections, contained sentences, concepts, authors, keywords, status) exists only while the paper's latest summary came from a model; a stub summary or none leaves the KG1 star only, and the Mapa says the AI builds the structure (KG1-UNIT-18, -22, VW1 e2e). The rule-based KG1 graph and the 16 fixed questions still work with AI off (ADR-0008 default unchanged).
4. **Internal only:** AI-proposed links between claims are used for question answering and never shown to students.

Then (2026-12-11, second round): the owner **approved both rule 7 sentences** (a background pack per concept; one paper's verified sentences for links), **rejected DeCS** ("this is not about sourcing the background is about actually understanding the knowledge domain, if you know the domain, you know the background needed"), and approved the `3ae4949` history rewrite. **Increment 4 built** the same day (KG1-UNIT-24…27, SEC-09, SEC-10; prompt `graph/links.v1.txt` awaits QFB review). Option D below is withdrawn; question 2 needs a domain-first strategy.

Third round (2026-12-11): offered field maps (from a field's literature, from the AI, or from the student's papers). The owner: "Again you are going about relationships between papers and not the actual knowledge." Every proposal so far modelled sources and papers; the owner asks for the knowledge itself. **Open: no strategy is agreed; nothing is built for question 2.**

Fourth round (2026-12-11). The owner: "The papers are references where the concept was first present and later used, so when you are scanning to paper you are basically scanning through a set of ideas, which add a new idea to the whole graph."

### Idea graph (owner confirmed 2026-12-11: "Yes, build it"; plan `docs/impl-plans/kg2-idea-graph.md`; increment 1 built)

```mermaid
flowchart LR
  I1["Idea: HbA1c reflects ~3-month glucose"] -->|"FIRST_IN"| R1["Reference paper (DOI)"]
  I2["Idea: SMS reminders change behaviour"] -->|"FIRST_IN"| R2["Reference paper (DOI)"]
  N["New idea: SMS reminders lower HbA1c in Mexican primary care"] -->|"BUILDS_ON"| I1
  N -->|"BUILDS_ON"| I2
  P["This paper"] -->|"USES"| I1
  P -->|"USES"| I2
  P -->|"ADDS"| N
```

- **The unit is an idea**, one statement of knowledge. Ideas are shared: the same idea used by many papers is one node.
- **Papers are references of ideas**: `FIRST_IN` points to the paper where the idea was first present; `USES` marks a later paper that relies on it; `ADDS` marks the new idea a paper contributes.
- **Reading a paper is walking its ideas**: the ones it uses (each with the reference where it came from) and the one it adds, which joins the graph and `BUILDS_ON` the ideas it used.
- **Background follows**: a paper's background is the ideas it uses, and what they build on, each traceable to its reference. **Contribution** is what it adds.
- **Where the reference comes from**: the paper's own in-text citations. A sentence that states an idea with a citation marker ("…[12]") names the reference where the idea was present. That needs the paper's reference list kept as DOIs (OP4 drops the references section today).
- **The AI is a tool on top**: it splits a paper's sections into ideas, marks each as used (cited) or added, links an added idea to the ideas it builds on, and matches an idea to the same idea already in the graph. Every idea carries its verbatim sentence, so OP5V still checks the quote.

## Question 2: a strategy for background sections (proposed 2026-12-11)

The problem the owner names: a background section must rest on an understanding of the knowledge under the concept, not on text the model makes up from a name. Three things follow:
- **anchor** each concept to an authority, so "HbA1c" means one known thing;
- **the knowledge underneath** comes from that authority's hierarchy (what the concept sits under), not from the model;
- **every sentence** of the explanation is traceable to a source, as summaries already are (OP5V).

What was checked (2026-12-11, web):
- OpenAlex topic `description` is AI-generated, and topics are research areas, not concepts: not an authority.
- OpenStax textbooks: their pages forbid ingestion into LLMs or generative AI offerings without permission, and some titles are CC BY-NC-SA. Not usable as model input.
- **DeCS** (BIREME/PAHO/WHO): Spanish, Portuguese and English health-science descriptors, about 735,000 terms (2025 edition), with scope notes and a tree hierarchy. Free under a licence agreement (individual or institutional), as an XML download or an API; it may be incorporated in a product with credit to PAHO/BIREME and the edition named; not sold or offered separately.
- **MeSH** (NLM): the English base of DeCS. Free after registration; credit NLM and name the version.

| Option | How it works | Upside | Cost | What gets hard |
|---|---|---|---|---|
| A. LLM from the concept name | One call per concept, labelled | Simple | Nothing checks it: the owner's objection | Wrong background looks as trustworthy as right |
| B. OpenAlex topic description | Lookup by ID | No new source | AI text, research-area level | Most prerequisites have no topic |
| C. Open textbooks | Retrieve passages | Teaching level | OpenStax forbids LLM ingestion; licences vary; mostly English | Licence per title |
| **D. Anchor in DeCS, explain from verified sources** | 1) match the concept to a DeCS descriptor locally (Spanish and English entry terms); the model only picks among candidate descriptors, seeing names only; 2) walk the DeCS tree up to show what the concept sits under, as concept nodes (the knowledge underneath), until a level the QFB lead marks as assumed for the course; 3) the descriptor's Spanish scope note, verbatim, credited with the edition; 4) sentences that use the concept from the paper's cited works (OpenAlex abstracts, by ID) and from the student's own papers, verbatim; 5) only then, with AI on, a short Spanish explanation written from items 3–4 as one evidence pack, every claim quoting it, checked by OP5V, labelled background | Every statement has a source; the hierarchy is curated, not generated; Spanish, made for Latin American health sciences | A DeCS licence (owner applies); a local data file (size `[verify]`); a rule 7 sentence for the step-5 pack | Concepts with no descriptor stay "sin anclar", with no background |
| E. The paper's references only | Cited abstracts | Follows the paper's lineage | Basics (p-value, HbA1c) are rarely in the references | Thin for exactly what students lack |

**Recommendation: D.** It is the only option where the knowledge underneath comes from a curated structure and every sentence a student reads can be traced to a source.
- If the DeCS licence is refused, fall back to MeSH (English scope notes; Spanish from the step-5 explanation only).
- **Check before students** (with the gold-set reviewers): on 50 prerequisite concepts from the practice papers, the anchor is right for at least 90%, and the QFB lead or physician judges the background right and at the course's level for at least 80%.
- **Owner decisions this needs:**
  - apply for the DeCS licence (individual or institutional);
  - where the data lives: shipped in the installer (no new host) or fetched from the DeCS API (a new host under rule 1);
  - a rule 7 sentence for step 5: "or one background pack: a descriptor's scope note and quoted sentences about one concept".

## Open questions for the owner (as first asked)

1. Is the structure above what you meant? Does "prerequisites make it obligatory to add sections" mean each prerequisite concept gets its own explanatory section?
2. Where should a background section come from?
   - written by the LLM, from the concept name only, labelled;
   - OpenAlex topic descriptions, looked up by ID;
   - both.
3. With AI off (the default), should the graph build the skeleton only (A), or should building the structure require AI (B)?
4. Should the AI-proposed links between claims be shown to students, labelled, or kept internal for question answering only?

## Revisit when

- The owner answers the questions above. This ADR then becomes Accepted or is rewritten.
- A student library passes about 5,000 papers, or a graph walk takes longer than 100 ms. Then reconsider the storage (ADR-0012's line).
