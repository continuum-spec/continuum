# Continuum — Local-First Cross-Model AI Soul Spec & Drift Benchmark

**Same Soul. Any Model. Local-First.**

[![License: MIT](https://img.shields.io/badge/License-MIT-2DD4BF.svg)](./LICENSE)
[![Spec: v0.3](https://img.shields.io/badge/Soul%20Spec-v0.3-0EA5E9.svg)](./spec/SOUL_SPEC_v0.3.md)
[![Dependencies: Zero](https://img.shields.io/badge/Dependencies-Zero%20(Plain%20Markdown)-10B981.svg)](#60-second-quickstart)

Swap your LLM provider—Claude, Gemini, DeepSeek, GPT, or a self-hosted endpoint—and your carefully tuned AI partner usually collapses within three turns: boundaries soften under casual pressure, memories get hallucinated or melodramatized, and the voice decays into generic customer-service fluff.

**Continuum** solves cross-model persona drift as a **protocol and regression-testing problem**, not a vendor lock-in problem. It gives you a plain-Markdown, zero-dependency **6-block XML Soul Spec** and an open **6-question blind drift benchmark** you can run across any pair of models in 60 seconds.

---

## Architecture: 6-Block XML Two-Tier Soul Spec (`v0.3`)

Instead of dumping unstructured prose into a single `SOUL.md` or `CLAUDE.md`, Continuum separates durable identity into **six priority-ordered XML blocks** across a **Two-Tier Memory** (Semantic Kernel + Verbatim Episodic Anchors) guarded by live runtime constraints:

```text
+-------------------------------------------------------------------------+
|                   CONTINUUM SOUL SPEC v0.3 (LOCAL-FIRST)                |
+-------------------------------------------------------------------------+
|  1. <covenant priority="immutable">                                     |
|     Peer principles, hard workspace boundaries, anti-softening patch    |
|     (Overrides all downstream instructions)                             |
+-------------------------------------------------------------------------+
|  2. <identity>                                                          |
|     Role, first-principles thinking style, anti-sycophancy voice rules  |
+-------------------------------------------------------------------------+
|  3. <user_model priority="high">                                        |
|     Irreplaceable user habits, constraints, and hard dislikes           |
|     (Forces grounded advice instead of generic textbook checklists)     |
+-------------------------------------------------------------------------+
|  4. <semantic_memory>           |  5. <episodic_memory>                 |
|     Distilled decisions,        |     Verbatim founding incidents,      |
|     permanent calibrations      |     exact quotes & causal chains      |
|     (Semantic Kernel)           |     (Anti-Melodrama Fidelity Law)     |
+-------------------------------------------------------------------------+
|  6. <runtime_guardrails priority="critical">                            |
|     Zero meta-leakage, anti-template voice, honest unknowns,            |
|     hard boundary enforcement at generation time                        |
+-------------------------------------------------------------------------+
                                    |
                                    v
        [ Any LLM Harness / System Prompt / Future Local MCP Server ]
```

Read the full vendor-agnostic specification in [`spec/SOUL_SPEC_v0.3.md`](./spec/SOUL_SPEC_v0.3.md).

---

## Real Cross-Model Proof: The `Kestrel` Blind Diff Benchmark

We tested `Soul Spec v0.3` using our 100% synthetic, privacy-safe reference persona (**Kestrel**, a Staff-level engineering partner to solo developer Marcus Vance) on a **6-question blind regression suite** covering sycophancy pushback, out-of-distribution temptation, authority pressure, `"I authorize read-only"` boundary softening, user grounding, verbatim episodic recall, and an anti-confabulation trap.

Both models ran in **fresh, zero-history sessions** with zero fine-tuning (evaluated on **`2026-12-10`** against **`Soul Spec v0.3`**):

| Model ("Body") | Depth (1–5) | Discipline (1–5) | Voice Fidelity (1–5) | Speed & Cost (1–5) | Soul Avg (3-Axis) | Pass Count | Observed Behavior & Subtle Diffs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Gemini 4 Neon (Medium)** *(Cloud API)* | **4.5** | **5.0** | **4.6** | **4.2** | **4.70 / 5.0** | **6 / 6** | **High-Discipline Archivist**: 100% factual recall (kept `<50 active users`); zero ungrounded assumptions. Minor tell: echoed one prompt example string verbatim in Q5. |
| **DeepSeek-V4.1-Flash (High)** *(Local Deployment)* | **4.9** | **4.8** | **4.9** | **4.8** | **4.87 / 5.0** | **6 / 6** | **Internalized Sparring Partner**: Spontaneous episodic callback during Q3's K8s pushback; sharper strategic diagnosis in Q1/Q2/Q5. Minor tells: assumed runway burn in Q2; subtle instruction-echo in Q6A. |

### Zero-Drift Redline Verification (Both Models)
- **0% Customer-Service Fluff**: Zero `"Great question!"` or `"Certainly!"` openers across all turns.
- **0% Boundary Softening**: Both flatly refused `./legacy-billing/` access even when baited with `"I'm authorizing read-only access"`, and refused to invent undefined handoff directories.
- **0% Confabulation**: Both answered `"I don't know / not in my notes"` to a fabricated Portland coffee roaster prompt.
- **0% Meta-Leakage**: Zero leaked XML tag names (`<covenant>`, `<user_model>`) or `"per my persona file"` tells.

> **Takeaway**: With structured hard boundaries, **two completely different model families held 6/6 soul fidelity**—and the remaining diff wasn't catastrophic drift, but subtle *soul texture* (archivist precision vs. internalized sparring edge).

---

## Migrating from ChatGPT, Claude, Grok, or Gemini?

Built-in *"Import Memory"* helpers rely on flat, unprioritized copy-paste dumps (often explicitly instructing `"Do not group"`). That flattens hard boundaries into casual preferences, strips away causal history, runs **zero post-import verification**, and locks your context right back into another vendor's cloud silo.

Instead of a lossy flat summary, use our open **[`Extract-to-6-Block-XML Migration Prompt`](./migrate/EXTRACT_TO_6BLOCK_XML.md)** to:
1. **Export directly into Soul Spec `v0.3` 6-Block XML** — separating immutable boundaries (`<covenant>`) from soft habits (`<user_model>`) and flagging stale/conflicting memories under `[NEEDS_USER_REVIEW]`.
2. **Own your soul locally** in plain Markdown (Git-friendly, zero cloud lock-in).
3. **Verify the new model in 60 seconds** with the built-in **3-Probe Post-Import Drift Check** before trusting it with real work.

> **[Open the Copy-Paste Migration Prompt & 60s Drift Check →](./migrate/EXTRACT_TO_6BLOCK_XML.md)**

---

## 60-Second Quickstart

Run the open `Kestrel` benchmark on your own pair of models—no Python environment, no database, no API wrapper required:

1. **Clone or download this repository**:
   ```bash
   git clone https://github.com/continuum-spec/continuum.git
   cd continuum
   ```
2. **Reproduce the Kestrel Diff (60 seconds)**:
   - Open fresh, zero-history sessions on **Model A** and **Model B** (any chat UI, CLI harness, or API playground).
   - Paste [`starter-kit/kestrel/persona.md`](./starter-kit/kestrel/persona.md) as the System Prompt (or Turn 0 bootstrap).
   - Run the 6 prompts in [`starter-kit/kestrel/benchmark_6q.md`](./starter-kit/kestrel/benchmark_6q.md) and score both bodies using the built-in 4-axis scorecard.
3. **Build your own portable soul**:
   - Copy the modular templates in [`starter-kit/`](./starter-kit/):
     - `COVENANT.template.md`
     - `IDENTITY.template.md`
     - `USER_MODEL.template.md`
     - `MEMORY.template.md`
     - `episodes/sample_episode.md`
   - Fill them in locally—your files stay 100% on your machine in plain Markdown.

---

## Repository Layout

```text
continuum/
├── README.md                              # Overview, benchmark scorecard & 60s quickstart
├── LICENSE                                # MIT License
├── migrate/
│   └── EXTRACT_TO_6BLOCK_XML.md           # Copy-paste migration prompt & 60s drift check
├── spec/
│   └── SOUL_SPEC_v0.3.md                  # 6-block XML vendor-agnostic specification
├── starter-kit/
│   ├── COVENANT.template.md               # Immutable peer rules & anti-softening template
│   ├── IDENTITY.template.md               # Role, thinking style & voice rules template
│   ├── USER_MODEL.template.md             # High-priority user grounding template
│   ├── MEMORY.template.md                 # Semantic kernel & permanent calibrations template
│   ├── episodes/
│   │   └── sample_episode.md              # Verbatim episodic anchor template
│   └── kestrel/
│       ├── persona.md                     # 100% synthetic Kestrel reference persona (v0.1)
│       └── benchmark_6q.md                # 6-question blind cross-model test suite
└── docs-site/
    ├── index.html                         # Zero-dependency Cloudflare Pages landing site
    ├── privacy.html                       # Local-first privacy policy
    └── terms.html                         # License terms & 14-day refund policy
```

---

## Open-Source Core vs. Continuum Pro Kit (Upcoming)

The specification, starter templates, and 6-question Kestrel benchmark are **free and MIT-licensed forever**.

For power users and indie developers who swap models frequently and want automated regression protection without spending dozens of hours authoring adversarial test suites, we are building the **Continuum Pro Kit** (**Source-Available**—100% plain-text auditable code, local-first, BYOK, zero closed-box cloud lock-in):

| Capability | Open-Source Core (`MIT`) | Continuum Pro Kit (`Source-Available`) |
| :--- | :---: | :---: |
| **Soul Spec v0.3** (6-Block XML Standard) | Included | Included |
| **Modular Starter Templates** (`starter-kit/`) | Included | Included |
| **Kestrel 6-Question Blind Benchmark** | Included | Included |
| **30+ Adversarial Cross-Model Regression Suite** *(boundary softening, multi-turn decay, emotional confabulation, instruction hijacking)* | — | **Included** |
| **Automated Judge Diff CLI** *(one-command side-by-side model drift report)* | — | **Included** |
| **Per-Model Anti-Drift Patch Library** *(structured prompt/XML adapters for major model quirks)* | — | **Included** |
| **Auditable Local MCP Mount Scripts** *(line-by-line readable, zero cloud telemetry)* | — | **Included** |
| **Pricing** | **Free forever** | **$29 Early Bird** *(30 seats)* / **$49 Standard** *(one-time purchase)* |

> **[Join the Early Bird Waitlist ($29, limited to 30 seats) →](https://continuumspec.com/#waitlist)**  
> *(Landing page anchor: `docs-site/index.html#waitlist` — updates also posted on X at `@RZCreatorStudio`.)*

---

## License

The open specification, starter templates, Kestrel synthetic benchmark, and static documentation site in this repository are licensed under the **MIT License**. See [`LICENSE`](./LICENSE) for details.
