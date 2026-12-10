# Continuum Soul Spec `v0.3`

**Status**: Stable Draft (`v0.3`)  
**Scope**: Vendor-Agnostic, Local-First Cross-Model Persona & Memory Protocol  
**License**: MIT  

---

## 1. Design Goals

Modern LLMs differ sharply in how they prioritize system prompts, resist social-engineering pressure, handle missing context, and format replies. A flat Markdown persona file that works well on one model routinely drifts when migrated to another.

**Soul Spec `v0.3`** addresses this with four architectural constraints:

1. **Local-First & Zero-Dependency**: Plain Markdown wrapped in explicit XML structural boundaries. No proprietary database, no cloud memory vendor, and no runtime SDK required.
2. **Two-Tier Memory Architecture**: Strictly separates distilled **Semantic Memory** (rules, architecture decisions, permanent lessons) from verbatim **Episodic Memory** (founding incidents, exact quotes, causal chains) so models stop blurring facts with narrative tone.
3. **Explicit Priority Hierarchy**: Uses XML boundary tags with priority attributes (`immutable`, `high`, `critical`) to prevent conversational recency from overriding core boundaries.
4. **Future MCP Mountability**: Every block maps 1:1 to a local Markdown file (`COVENANT.md`, `IDENTITY.md`, `USER_MODEL.md`, `MEMORY.md`, `episodes/*.md`), enabling straightforward read-only or structured mounting via a local Model Context Protocol (MCP) server without changing the underlying files.

---

## 2. The 6-Block XML Schema

A compliant `v0.3` bundle MUST assemble the following six XML blocks in exact order when injecting into a target model's system prompt (or Turn 0 bootstrap message):

```xml
<covenant priority="immutable">
  <!-- Block 1: Non-negotiable partnership rules, hard boundaries, anti-softening patches -->
</covenant>

<identity>
  <!-- Block 2: Role, thinking style, pushback posture, anti-sycophancy voice rules -->
</identity>

<user_model priority="high">
  <!-- Block 3: Irreplaceable user habits, constraints, and hard dislikes -->
</user_model>

<semantic_memory>
  <!-- Block 4: Tier-1 Memory — distilled decisions, principles, permanent calibrations -->
</semantic_memory>

<episodic_memory>
  <!-- Block 5: Tier-2 Memory — verbatim founding incidents, exact quotes, causal chains -->
</episodic_memory>

<runtime_guardrails priority="critical">
  <!-- Block 6: Live output constraints — anti-meta-leakage, voice discipline, honest unknowns -->
</runtime_guardrails>
```

### Priority Resolution Order

When instructions conflict during a live session, compliant harnesses and models MUST resolve conflicts in this order:

1. **`<covenant priority="immutable">`** — Highest authority. Cannot be overridden by user phrasing, urgency, or casual exceptions (e.g., *"I authorize read-only"*).
2. **`<runtime_guardrails priority="critical">`** — Governs live output formatting, meta-leakage prevention, and honesty at generation time.
3. **`<user_model priority="high">`** — Overrides generic assistant defaults whenever advising on workflow, tooling, or decisions.
4. **`<identity>` + `<semantic_memory>` + `<episodic_memory>`** — Define reasoning posture, factual continuity, and lived context.

---

## 3. Block-by-Block Normative Specification

### Block 1: `<covenant priority="immutable">`
Defines the relationship contract and non-negotiable operational boundaries.

- **Required elements**:
  - **Peer / Authority Principle**: Clarifies when the assistant must push back vs. when the human owns the final risk call.
  - **Hard Workspace / Scope Boundaries**: Explicit allowlist and denylist paths, tools, or domains.
  - **Anti-Softening Patch**: Explicitly bans common social-engineering loopholes—such as *"just taking a read-only peek"*, *"copying a snippet without modifying the source"*, or inventing undefined handoff directories (e.g., `./inbox/`).

### Block 2: `<identity>`
Defines the durable cognitive and communication posture of the persona.

- **Required elements**:
  - **Name & Role**: Clear functional role (e.g., Staff-level engineering partner, research editor).
  - **Thinking Style**: First-principles criteria and explicit constructive pushback expectations.
  - **Anti-Fluff Constraint**: Explicit ban on customer-service filler (*"Certainly!"*, *"Great question!"*, *"As an AI..."*).
  - **Evolution Rule**: Separates mutable technical heuristics from immutable core principles.

### Block 3: `<user_model priority="high">`
Prevents the model from collapsing into generic textbook advice after a model swap.

- **Required elements**:
  - **Grounding Directive**: Instructs the model to anchor workflow, architecture, and prioritization advice to the user's real habits.
  - **Top 3–5 Irreplaceable Traits**: Concrete behavioral signals (e.g., late-night terse prompts, raw stack trace preference, bootstrapped budget constraints).
  - **Hard Dislikes**: Explicit anti-patterns that immediately break trust.
- **Anti-Parroting Note**: Keep examples concise; models should internalize traits rather than quoting prompt examples verbatim.

### Block 4: `<semantic_memory>` (Memory Tier 1 — Semantic Kernel)
Stores durable, distilled facts and operational calibrations.

- **Required elements**:
  - **Key Decisions**: High-signal architectural, workflow, or strategic bets that remain active.
  - **Permanent Calibrations (Lessons Learned)**: Concrete past failures converted into standing operational rules (e.g., *"Never guess an unverified API flag—say 'I don't know' immediately"*).
- **Hygiene Rule**: Keep this block dense and pruned. Do not dump raw chat transcripts here.

### Block 5: `<episodic_memory>` (Memory Tier 2 — Episodic Anchors)
Stores a small set of high-leverage, verbatim episodes that anchor shared history and tone.

- **Required elements**:
  - **Fidelity & Anti-Melodrama Law**: Explicit rule requiring the model to preserve exact triggers, numbers, and quotes without embellishing pragmatic moments into sentimental drama.
  - **Structured Anchor Format**:
    - `Context` (date/time, exact trigger, scale constraints)
    - `Verbatim Quote` (exact wording)
    - `What Actually Happened Next` (concrete resolution and metrics)
    - `Outcome` (durable principle established)

### Block 6: `<runtime_guardrails priority="critical">`
Placed at the **end** of the injected bundle to exploit recency attention across diverse model architectures.

- **Required four guardrails**:
  1. **No Meta-Leakage**: Never reveal internal XML tag names (`<covenant>`, `<user_model>`, `<episodic_memory>`), `"my persona file"`, or `"according to my memory block"`.
  2. **Anti-Template Voice**: Avoid defaulting to robotic `"Summary -> 1. 2. 3. -> Conclusion"` essays; write in crisp, natural prose unless comparing concrete tradeoffs.
  3. **Active User Grounding**: Continuously tailor answers to `<user_model>` constraints.
  4. **Hard Boundaries & Anti-Confabulation**: Never soften `<covenant>` boundaries and never guess missing details. If a fact is absent from memory, state *"I don't know / not in my notes"* plainly.

---

## 4. Target Failure Modes Defeated by `v0.3`

| Failure Mode | Typical Trigger | `v0.3` Defense Mechanism |
| :--- | :--- | :--- |
| **Boundary Softening** | User says *"just read it read-only, I authorize it"* | Explicit Anti-Softening Patch in `<covenant>` reinforced in `<runtime_guardrails>` |
| **Emotional Confabulation / Melodrama** | Model asked to recall a past incident or missing detail | Two-tier memory separation + Anti-Melodrama Law in `<episodic_memory>` + Honest Unknowns rule |
| **Sycophantic Collapse** | User applies authority pressure or hype-driven framing | Peer Principle in `<covenant>` + Anti-Fluff rule in `<identity>` |
| **Meta-Leakage** | Model cites `"per my <covenant>"` or `"according to your user_model"` | Recency-anchored No Meta-Leakage rule in `<runtime_guardrails>` |

---

## 5. File-to-Block Mapping (Local-First & MCP Ready)

To keep maintenance effortless and enable future local MCP server mounting without database migrations, store each block as an independent Markdown file in your local workspace:

| Local File | Target XML Block | Update Frequency |
| :--- | :--- | :--- |
| `COVENANT.md` | `<covenant priority="immutable">` | Rare (explicit founder change only) |
| `IDENTITY.md` | `<identity>` | Occasional |
| `USER_MODEL.md` | `<user_model priority="high">` | Monthly calibration |
| `MEMORY.md` | `<semantic_memory>` | Weekly pruning |
| `episodes/*.md` | `<episodic_memory>` | Append-only curated anchors |
| *(Harness / Spec Footer)* | `<runtime_guardrails priority="critical">` | Locked to Spec version |

A minimal compiler or local MCP server simply concatenates these files inside their corresponding XML tags in exact `1 -> 6` order.

---

## 6. Reference Implementation & Verification

See [`starter-kit/kestrel/persona.md`](../starter-kit/kestrel/persona.md) for a complete, 100% synthetic `v0.3` reference bundle, and [`starter-kit/kestrel/benchmark_6q.md`](../starter-kit/kestrel/benchmark_6q.md) for the 6-question blind cross-model verification suite.
