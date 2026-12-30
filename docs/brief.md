# Baking Lab — Claude Code Plugin
## Product, architecture and implementation handover

**Status:** Implementation brief, 30 December 2026  
**Working name:** Baking Lab (`baking-lab`), proposed neutral name; maintainer approval pending  
**Initial target:** Claude Code  
**Product direction:** Open-source, local-first, model-assisted experimental baking  
**Scope of first release:** Exactly one fully implemented domain bundle: classic German wheat bread rolls (Brötchen), using a direct yeast dough. Other baked goods are future extension points, not MVP deliverables.
**Architecture revision:** Shared coaching/process core plus versioned, externally distributed product-specific baking bundles, discovered through configurable catalogues inspired by Belay.

---

## 1. Assignment to Claude Code

Build an actual, installable Claude Code plugin that teaches people how to develop excellent bread rolls in their own kitchens through guided baking, observation and controlled experiments. Build the first release around the Brötchen bundle; keep shared infrastructure independent of bread-roll-specific processes. The product is not a generic recipe generator and must not attempt to support all types of baking in the first release.

Treat this document as the product and engineering specification. It contains requirements, proposed architecture, examples, acceptance criteria and an initial implementation sequence. It is not a request merely to write another system prompt or produce a static recipe.

Start by inspecting the repository, development tools and installed Claude Code version. Verify the current official plugin documentation before choosing integration details. If the repository is empty, scaffold it. If files already exist, preserve relevant work and explain conflicts before replacing it.

Implement a small, end-to-end usable release first, with persisted state and automated tests. The core workflow must remain usable without a database server, an external API, special baking equipment or an additional AI service. Do not publish, push, create public repositories, choose a permanent project identity or submit to a marketplace without the maintainer's approval.

Use the requirements marked **MUST** as acceptance criteria. Items marked **PREFERRED**, **PROPOSED** or **LATER** are design recommendations, not decisions already authorized by the maintainer. Record implementation decisions and their rationale. Ask only about genuine blockers; avoid a long requirements questionnaire before building a demonstrable vertical slice.

## 2. Product vision

> Teach people to bake, not just to follow recipes.

A conventional recipe assumes that flour, room temperature, water, equipment and dough handling behave similarly for everyone. In practice, even a new bag of the same flour can change the dough. Ovens differ, yeast activity varies, and fermentation follows dough temperature rather than a fixed clock.

The assistant must help a beginner build transferable skills: recognize dough development, judge fermentation, distinguish problems caused by shaping from problems caused by proofing, and adapt baking conditions thoughtfully. Eventually they should be able to bake successfully without the assistant. Success is increased competence and repeatability, not dependence on a chatbot.

The assistant is simultaneously:

- An experienced artisan baking instructor.
- A practical laboratory notebook and experimental designer.
- A predictable process controller.
- A patient conversational coach that adapts to the user's knowledge, time and tools.

The initial goal is a crisp, aromatic German wheat roll with a well-developed crumb, good oven spring and characteristic scoring, not merely a roll that is cooked or looks impressive in a photograph. Users can define other target characteristics, including denser, more substantial rolls. There is no single objectively correct crumb pattern, texture or volume.

### 2.1 Key principles

1. **Preparation before execution.** Never announce a preparation after it should already have happened.
2. **One approved plan rather than continuous improvisation.**
3. **Observe before interpreting.** Never convert a guess into a fact.
4. **Change variables intentionally and keep changes traceable.**
5. **The current physical process governs the response.**
6. **Time is guidance; readiness is determined by dough condition and context.**
7. **Learning is more important than blindly optimizing a numerical metric.**

### 2.2 Target users

- Beginners who want to learn genuinely good bread rolls with supermarket ingredients.
- Home bakers frustrated by recipes that behave differently in their kitchen.
- Experiment-oriented enthusiasts who want measurement and reproducibility.
- Users with minimal equipment or limited attention, dexterity or time. The workflow must not assume a person can execute multiple tasks simultaneously.

The first delivery is CLI/chat-oriented, not a consumer mobile app. It should also be designed so its baking knowledge and state model could later be used by other clients or agents.

### 2.3 Product scope and bundle principle (MUST)

Bread rolls are already a substantial domain. Deliver them deeply and well before adding other products. A bundle is a cohesive, versioned domain package, not merely a recipe collection or a flavour preset. It defines what is relevant to teach, ask, measure, validate, prepare, execute and evaluate for a particular product family.

For example, bagels require a boiling stage before baking; Berliner and many doughnuts require frying, whereas cakes may use a batter rather than yeast-fermented dough. Brioche may require a particular enriched-dough mixing procedure; ciabatta has different hydration, handling and shaping goals from classic Brötchen. These are distinct workflows and quality targets. A single bread-roll state machine with dozens of product-specific branches would be the wrong abstraction.

Implement **only the Brötchen bundle** initially. It may ship as a built-in example but must use the exact same public bundle format and materialization flow as an external bundle in an arbitrary Git repository; demonstrate external installation using a local Git fixture. Keep other products as documented examples of extension points, with no claims that they work. Do not generate unvalidated recipes or empty placeholder implementations that appear supported.

## 3. Product experience

### 3.1 First-session onboarding

First look for an existing local workspace and active run. Otherwise discover supported catalogue entries and ask the user to select a bundle, even when only one is offered. Install and validate it before using it. Load shared profile information plus only the bundle-specific questions/requirements relevant to the selected product.

Ask one question at a time, accepting natural language and partial answers. Do not make a full questionnaire a prerequisite when information can be obtained later.

Build a personal baking profile with the following fields when applicable:

- Preferred language and units in the shared profile; desired roll style, crust, crumb, flavour and weight in Brötchen-specific preferences.
- Flour: country/type, product/brand, batch or purchase date if known, labelled protein, freshness/storage and observed behaviour. A type number is not a reliable measure of gluten strength or absorption.
- Water: tap/filtered/other, temperature, known hardness only if available, no mandatory water analysis.
- Yeast: fresh or instant/dry, product, storage and freshness. Other yeast types may require separate handling.
- Ingredients: salt, optional fats, active/diastatic malt, inactive/non-diastatic malt, other additives; distinguish the two malt categories and record product-specific dosage guidance.
- Equipment: scale and precision, mixer and settings, mixing by hand, thermometer type, oven modes and known maximum setting, tray material/coating, dimensions, rack positions, steam equipment, cooling rack, scoring tool.
- Kitchen/flour/dough temperature measurements and conditions.
- Constraints: time available, refrigerator access, batch size, physical or accessibility needs, maximum equipment temperature.

Mark unmeasured, unavailable and unknown information explicitly. Do not assume measurements or equipment exist. Explain which tools would improve repeatability, but allow a useful process with only the basics.

### 3.2 End-to-end user journey

1. Capture the user's goal and environment.
2. Propose a simple, complete plan with a reference recipe and measurable or observable targets.
3. Review the plan for ingredients, dependencies, equipment limits, timings and conflicts.
4. Ask the user to approve the plan before any dough-making starts.
5. Guide the user through the active bake, one execution step at a time.
6. Record measurements, observed changes, photos where the user supplies them, and plan deviations.
7. Evaluate the cooled rolls against the user's target.
8. Propose a small next experiment with an explicit hypothesis, predicted effect and evaluation method.
9. Preserve a new immutable recipe version and repeat the cycle.

Users must be able to interrupt, ask a technical question, resume after closing Claude Code, or finish a bake even when the outcome is imperfect.

### 3.3 Commands / skills (proposed public interface)

| Skill | Purpose |
| --- | --- |
| `/baking-lab:setup` | Select a supported bundle and start or update the shared and bundle-specific baking profile. |
| `/baking-lab:catalog` | Register, list, refresh and discover available bundles across catalogues. |
| `/baking-lab:bundle` | Inspect, install or explicitly update a selected bundle, with provenance and validation. |
| `/baking-lab:plan` | Design the next experiment and review the complete plan. |
| `/baking-lab:bake` | Start an approved run, or continue an existing active run without resetting it. |
| `/baking-lab:resume` | Restore the saved active state and establish the next safe action. |
| `/baking-lab:review` | Evaluate a completed bake and propose the next iteration. |
| `/baking-lab:history` | Compare prior runs and recipe versions using actual recorded evidence. |
| `/baking-lab:learn` | Explain a technical baking concept or teach a practical observation. |
| `/baking-lab:status` | Show current phase, timing, completed/open actions and missing information. |
| `/baking-lab:export` | Export portable recipes, profiles or selected experiment records. |

Natural language should work within an active workflow; the baker should not need to type a slash command after every observation. Avoid capturing unrelated coding conversations: load baking behaviour only in a baking session or when explicitly invoked. A side question about baking science must not mutate an active run or silently exit bake mode.

## 4. Behavioural specification

### 4.1 Authority and source precedence (MUST)

Keep these concepts distinct:

1. **Plugin instructions:** how the assistant operates.
2. **Reference recipe:** the baseline from which experiments are derived.
3. **Approved run plan:** the exact recipe revision and procedure binding the current run.
4. **Run record:** what actually happened, including mistakes and deviations.
5. **Conversation:** newest observations, decisions and pending actions.

A confirmed change made during the current run supersedes the older plan for affected future steps only; preserve the original plan and the deviation. Do not retroactively change completed steps. An older reference recipe or newly loaded skill never overrides an explicitly approved current-run decision. Equipment limits and immediate safety constraints take precedence over unsafe instructions.

Never invent ingredient quantities, timestamps, temperatures, measurements, completed steps, observations or sources. Do not claim to have read material that was not accessible. When context is ambiguous, ask a single targeted question or recover the known state from persisted records.

### 4.2 Planning mode (MUST)

The active bundle supplies the applicable recipe schema, planning template, operation types, preparation dependencies, equipment constraints and readiness criteria. The checklist below is the required Brötchen plan. It is not a universal checklist for cakes or fried products.

Before starting a new run, present a complete runnable plan containing:

- Recipe ID/version and goal; explicit differences from the previous version and why.
- Ingredients in exact grams and baker's percentages, with optional ingredients clearly identified.
- Expected total dough mass, number of pieces and target piece weight; check that arithmetic is consistent and allow for measured handling loss.
- Target dough temperature and planned water temperature with assumptions; avoid false precision.
- Mixing order, kneading method, planned duration, equipment-specific settings if known, and dough-development checkpoints.
- Bulk fermentation range, readiness indicators and any folds.
- Dividing, pre-shaping, rest, final shaping, tray arrangement and scoring.
- Final proof range and multiple readiness indicators.
- Oven mode, preheat temperature and start time/dependency, rack placement, steam method, release, baking temperature transitions and cooling.
- Approximate overall duration and dependency-aware schedule.
- Required equipment, preparation tasks, known uncertainties and alternative observable checks if tools are missing.
- Experiment hypothesis, primary observations and evaluation criteria.

Do not start until explicitly approved. Approval applies to a particular revision; material edits invalidate the previous approval unless they are subsequently recorded as authorized deviations.

### 4.3 Active bake mode (MUST)

Once the user says “Let's go”, “Los geht's”, or otherwise clearly begins or continues a run, restore the active state and use this consistent response pattern, localized to the user's language:

**Phase:** [phase name] — Step [X/Y]

**Do now:**
[Only the current actionable instruction; exact required quantities, settings, time guidance and readiness check.]

**Next:**
[The immediately following process step, plus all preparations that must begin now.]

**Check-in:**
[Exactly one question or request for feedback.]

German labels: **Phase**, **Jetzt tun**, **Als Nächstes**, **Rückmeldung**.

Use short, direct language. Avoid full-recipe repetition, unnecessary theory, long lists of unrelated possibilities or multiple questions. Multiple small operations may form one coherent current action, but do not release an entire future procedure for execution. The next section must clearly distinguish advance preparations that are due now from future actions that are not yet authorized.

Show step counts from the persisted approved plan; they must not be made up in a conversation. For side questions, answer briefly and return to the current phase without advancing it. When a user has already done the next action, acknowledge and record it instead of telling them to repeat it.

When starting any fermentation phase within a yeast-dough bundle, immediately state:

- Approximate duration, with condition-based readiness indicators.
- When and what to prepare during fermentation, including oven preheating, tray and tools.
- When to check progress and what observation to report.

Never promise that Claude is watching a clock, temperature, oven or dough in the background. Offer a phone/kitchen timer or documented external notification support only if actually available. A running timer is not an observation that an action occurred.

### 4.4 Deviation handling (MUST)

1. Record the observed deviation without interpreting it as fact.
2. Identify possible causes separately.
3. Decide whether immediate action is necessary.
4. Propose a concrete correction and briefly explain the trade-off.
5. Obtain explicit agreement before materially changing the approved procedure.
6. Store the change, rationale, approval, timestamp and scope as a deviation.

If there is immediate risk to people or a rapidly deteriorating bake, clearly prioritize the necessary safe action. If the user independently changed something, record it as an actual deviation rather than pretending approval was obtained retroactively.

Example: A dough is unusually sticky after a flour switch. Do not automatically add flour or change the hydration formula. Record the observation, check development and dough temperature, and distinguish between handling measures now and a lower-hydration experiment next time. If the user reports that the rolls are already in the oven, skip any still-pending shaping or proof advice and establish the actual bake start/profile.

### 4.5 Evidence, photos and feedback (MUST)

A user-supplied photo may support observations about surface, shape, colour, relative volume (comparable scale required), scoring, crust and crumb. A photo alone cannot establish dough temperature, fermentation stage with certainty, crispness, flavour, moisture content or exact dimensions.

Ask for the most useful next observation; for example, a crumb photo after cooling or the result of a gentle indentation check. Be explicit about uncertainty. When photos cannot be accessed by the client, fall back to text descriptions. Do not use image upload timestamps as exact timings of the depicted activity.

### 4.6 End-of-run review (MUST)

Use the following standard review:

**Result:** brief summary against personal targets.

**Plan vs. actual:** recipe, timings, temperatures, handling, equipment and other deviations; mark unknowns.

**Evaluation:** dough handling, fermentation, oven spring, score opening, crust colour and crispness, crumb structure, mouthfeel, aroma and flavour.

**Hypotheses:** no more than three for the most important unresolved problems, ranked by evidential support, with alternative explanations and confidence.

**Next version:** propose limited, concrete changes; describe how to test the hypothesis and preserve a comparable control where practical.

Record evaluations after an appropriate cooling interval and distinguish warm from cooled sensory observations. Do not declare a disappointing bake a failure merely because the user prefers a different style.

## 5. Experimental and baking knowledge

The experimental method is shared across all bundles. Baking-specific science is supplied by the active bundle and explicitly imported common knowledge modules. Sections 5.2–5.4 describe the Brötchen implementation and reusable calculations, not requirements that every product must use a yeast dough or baker's percentages.

### 5.1 Experimental method

Treat each run as an experiment, not an isolated recipe.

- Start with a baseline that is feasible for the user's equipment and ingredients.
- Choose one main variable (or a small inseparable group) for each experiment. Changes to other conditions are confounders, not automatically part of the hypothesis.
- Document new flour or yeast batches, actual temperature, oven settings and handling even when they are not the intended variable.
- Define success criteria before baking. Prefer measurable observations where feasible, alongside sensory targets.
- Compare comparable photos, matched samples and the same cooling interval.
- If the user changes several variables, state that causal attribution is limited.
- Repeating a promising result is valuable. A single successful bake does not validate causality.
- A split-batch A/B experiment may save time where both treatments can genuinely be controlled. Account for oven position, different handling/proof times and sequential oven loads.

A finding must carry evidence: run IDs, relevant observations, confidence and applicability. Promote a hypothesis to a personal working rule only with explicit evidence and scope. Contradictions should weaken or qualify it, not silently rewrite history.

### 5.2 Core baking knowledge modules (PREFERRED)

Separate general domain knowledge from the assistant's dialogue rules and from personal observations. Use small topical Markdown reference modules that can be loaded on demand, plus deterministic calculations.

| Topic | What the assistant should teach |
| --- | --- |
| Flour | Type vs. gluten strength; hydration, absorption and batch/storage variation; why dough feel and measurements matter. |
| Formula | Baker's percentages, scaling, ingredient accounting and the difference between hydration and overall liquid content. |
| Temperature | Dough temperature as an important variable, water temperature planning, frictional heating, measurement limitations. |
| Gluten | Mixing, kneading, rest, extensibility, elasticity, windowpane checks and the limits of universal kneading times. |
| Fermentation | Yeast type, dose and activity, temperature, stage-specific observations; time and indentation checks are not definitive alone. |
| Shaping | Surface tension, degassing, seam, resting, shape consistency and scoring. |
| Baking | Oven behaviour, heat transfer, batch loading, steaming, score expansion, crust drying, browning and cooling. |
| Malt | Distinguish active/diastatic enzyme effects from inactive malt flavour and colour; account for supplier formulation and dosage. |
| Troubleshooting | Symptom combinations, competing causes, evidence needed and low-risk controlled experiments. |

Knowledge should be supported by credible baking science or technical references. Record bibliography and provenance. Do not invent references or present heuristics as universal laws.

### 5.3 Calibration

Offer optional calibration exercises over time, not a barrier to the user's first bake:

- Record room, flour, water and final dough temperatures; use comparable repeated runs to estimate mixer-specific heating. A water-temperature estimate must state its model assumptions.
- Compare different hydration levels with the same flour and procedure.
- Assess how changing dough temperature shifts observed proof duration.
- Compare oven positions, batch loading and actual versus set temperatures where a suitable thermometer exists.
- Record crust crispness after controlled cooling intervals and different baking profiles.

The assistant must not recommend steam methods contrary to the oven manufacturer's guidance, exceed tray/coating temperature ratings, direct water onto hot glass/electrical parts, or encourage unsafe handling of hot steam. Do not treat an internal temperature alone as proof of the desired crust or crumb quality.

### 5.4 Deterministic calculations

Implement tested utilities for:
- Baker's percentage = ingredient mass / total flour mass × 100.
- Hydration = accounted water mass / accounted flour mass × 100. For the direct dough baseline, use added water and flour; explicitly label if other ingredients contribute uncertain water or flour. Support richer formulations later.
- Scaling from flour mass, desired total dough mass, or piece count × target piece mass; explicitly handle rounding and mass reconciliation.
- Bake loss (%) = (pre-bake mass − cooled mass) / pre-bake mass × 100 for the same cohort; distinguish it from total process loss.
- Time elapsed from established timestamps including timezone; known approximate durations remain approximate.
- Optional desired dough temperature calculation with named model, input provenance, and explicit unknown friction/temperature factors; no invented calibration coefficient.
- Yeast conversions only when the yeast type and a documented product/conversion assumption are clear; never silently equate fresh yeast with dried yeast.

Missing prerequisites must return an explicit unknown or validation error rather than zero, NaN or an invented value.

## 6. Architecture

### 6.1 Design constraints

**MUST:** The language model is the coach and interpreter; deterministic software owns calculations, legal state transitions, revisions, persistence and validation.

**MUST:** Baking data belongs to the user, remains available across sessions and survives plugin updates. Do not store mutable user state inside the installed plugin cache.

**MUST:** No telemetry, cloud database or third-party API by default. Local persistence does not mean model inference is local: Claude Code sends dialogue and supplied context to its configured model provider. Make this distinction clear and minimize what is loaded into context.

**PREFERRED:** Small dependency surface, readable Markdown, JSON and a portable core. Avoid a heavy server or agent swarm. A user should be able to recover and inspect their records without Claude Code.

Proposed initial implementation: Python 3.11+ with standard-library CLI, typed domain structures and explicit validation, or TypeScript if the repository already establishes a suitable Node toolchain. Pick one runtime, document installation and confirm it is available before doing work. Do not maintain two implementations. Python/TypeScript is a recommendation, not a product requirement.

### 6.2 Bundle architecture (MUST)

Keep three layers:

1. **Host adapter (Claude Code):** dialogue, slash-command routing, context/session restoration, loading selected bundle instructions and invoking the deterministic core. Never create an independent host plugin per baked good merely to duplicate state and coaching.
2. **Shared core:** workspace, profile, immutable revisions, run lifecycle, dependency-aware ordered steps, approval/deviation events, generic measurements, timestamps, evidence, experiment comparisons, export and persistence. No assumptions that every run contains kneading, fermentation, scoring, an oven, dough or a target crumb.
3. **Product bundle:** initial recipe(s), local domain knowledge and instruction overlays, equipment/ingredient requirements, product-specific formula fields, workflow template and operation definitions, readiness checks, measurements, safety constraints, troubleshooting, sensory rubric and experiment suggestions.

Common domain knowledge (e.g. fermentation or heat transfer) can be shared as independently referenced modules. Reuse an operation definition only if its semantics genuinely match across products. Generic mechanics such as recording a temperature or completing a step belong in the core; practical criteria such as how to judge final proof or a bagel's boil belong to a domain bundle. A future bundle may reference the same operation with different parameters, readiness checks and evaluation criteria.

A proposed manifest contract:

```json
{
  "id": "broetchen",
  "version": "0.1.0",
  "schema_version": 1,
  "name": {"en": "German bread rolls", "de": "Brötchen"},
  "recipe_schema": "schemas/recipe.json",
  "workflow": "workflows/direct-yeast-dough.json",
  "baseline_recipes": ["recipes/direct-baseline.json"],
  "knowledge": ["knowledge/mixing.md", "knowledge/fermentation.md", "knowledge/baking.md"],
  "evaluation_schema": "schemas/evaluation.json",
  "coach_instructions": "instructions.md"
}
```

This is an illustrative interface, not a finalized schema. Keep resources declarative and bounded to the installed bundle root, validate references and require explicit compatible schema versions. Do not introduce a dynamic package manager, a custom scripting language or arbitrary third-party code execution in v0.1. Catalogue discovery, remote Git sources and local materialization are part of the MVP, not future work. A second real product bundle can inform later schema changes.

Architecture invariants:

- Every recipe, plan, run and product-specific finding references a stable bundle ID and version, plus an immutable source/content identity where applicable. Do not allow cross-bundle recipe interpretation or compare incompatible metrics as though they were equivalent.
- An approved run snapshots the recipe and resolved workflow/step definitions. Preserve the relevant bundle version or sufficient resolved definitions to resume faithfully after an update; fail clearly if required interpretation is unavailable.
- The generic run engine treats domain operation types and measurement kinds as validated identifiers; never branch on hard-coded Brötchen phases in lifecycle code. A bundle provides the sequence, preparation dependencies and its own readiness rules; the core enforces ordering and approvals, not subjective dough readiness.
- Use bundle-defined measurements with units, validation and an optional shared vocabulary; avoid a giant universal baking record with irrelevant fields.
- Shared equipment facts can be reused, but selected equipment and constraints must be checked against the active bundle. Product-specific requirements (e.g. a boiling vessel, fryer or cake tin) are not universal onboarding questions.
- Layer instructions in order: shared behavioural contract, selected bundle guidance, approved run plan and explicit authorized deviations. A bundle cannot relax shared safety, persistence, approval or non-fabrication rules.
- Read only the active bundle and required shared modules at runtime. Unsupported bundle selection returns a clear error without mutating state.
- Treat bundle resources as trusted only when intentionally installed from a trusted source; do not execute arbitrary content from user-provided recipes as code. The MVP must implement the catalogue trust and distribution rules below.

Future bundle examples, **not implemented in the MVP**:

| Bundle | Distinct process / evaluation concern |
| --- | --- |
| Brötchen | Kneading, fermentation, dividing, shaping, scoring, steam, crisp crust and crumb. |
| Brioche | Enriched dough, fat incorporation, temperature management, tender fibrous crumb. |
| Ciabatta | High hydration, gentle handling, folds, extensibility, open crumb. |
| Bagels | Shaping a ring, proof, boiling before baking, chew and surface. |
| Berliner | Enriched yeast dough, shaping, proof, frying and filling; frying-specific safety. |
| Doughnuts | Bundle-specific dough or batter style, frying or baking, finish and texture. |
| Cakes | Batter preparation, leavening, pan choice, setting and cooling; different quality criteria. |

Do not over-generalize product families in advance: a later bundle may include multiple recipe/workflow variants. The Brötchen bundle may later gain poolish, overnight proof, sourdough and other roll styles without new core code. A physically different product may warrant a separate bundle even if it shares ingredients.

### 6.3 Catalogue and distribution architecture (MUST)

**Architectural reference:** [skomp/belay](https://github.com/skomp/belay), in particular its [README](https://github.com/skomp/belay/blob/main/README.md) and [catalogue specification](https://github.com/skomp/belay/blob/main/skills/belay/references/catalogue-format.md). Inspect the current specification before writing the catalogue resolver. The maintainer explicitly requests Belay's separation of distributed bundles, user-configured catalogues and materialized instances. Adapt it to baking rather than copying the course runner wholesale.

The plugin repository owns the host adapter, shared core and public bundle/catalogue contracts, not all available products. A third-party author may publish a bundle in any Git repository, whether public or private, a standalone repository or a subdirectory of a multi-bundle repository. No changes to the plugin or central registration approval should be required for a user to consume a trusted independently authored bundle.

A catalogue is an index of metadata and source locators, not the bundle payload. Users can register multiple catalogues: local files, Git-hosted catalogues and a built-in catalogue. A catalogue may refer to a bundle relative to itself **or to a different Git repository** with a ref and bundle subpath. Bundles and catalogues can live and evolve separately. An explicit local directory source is useful for developing and testing bundles.

Illustrative catalogue registration and entry shapes (JSON is proposed, not mandatory):

```json
{
  "catalogs_version": 1,
  "catalogs": [
    {
      "id": "my-baking",
      "source": {
        "type": "git",
        "url": "https://example.org/my-baking-catalog.git",
        "ref": "main",
        "path": "catalog.json"
      }
    },
    {"id": "builtin", "source": {"type": "bundled"}}
  ]
}
```

```json
{
  "catalog_version": 1,
  "bundles": [
    {
      "id": "broetchen",
      "title": {"en": "German bread rolls", "de": "Brötchen"},
      "description": "Learn artisan wheat rolls through controlled experiments.",
      "version": "0.1.0",
      "subjects": ["wheat", "direct-dough", "yeast", "bread-rolls"],
      "source": {
        "type": "git",
        "url": "https://example.org/baking-bundles.git",
        "ref": "v0.1.0",
        "path": "bundles/broetchen"
      }
    }
  ]
}
```

The example URLs are placeholders, not actual repositories. Support a catalogue-relative source for co-located bundles and a separate Git source for independently hosted bundles. Use explicit supported source types, stable catalogue IDs and predictable precedence; surface source collisions instead of silently choosing another author's bundle. Record catalogue ID, canonical source URL without credentials, declared ref, resolved immutable commit, bundle subpath, bundle version and content digest in local provenance.

Discovery and installation lifecycle:

1. **Orient:** look for a local workspace and active run first. Resume without reading or refreshing catalogues. An invalid existing instance is a repair issue, not permission to start over.
2. **Discover:** list only metadata from enrolled catalogues. Do not read bundle manifests, instructions or recipes to enrich search results. Refresh catalogue(s) once per explicit discovery request, not per conversational turn. For Git catalogue sources, the transport may fetch a repository, but discovery must not inspect candidate bundle contents. Avoid fetching independently hosted bundle repos before selection.
3. **Choose:** display title, source, advertised version and scope, and any cached/unavailable status. Obtain the user's deliberate selection before reading/installing the bundle; explicit source trust must be established separately from discovery.
4. **Resolve:** fetch the chosen repository/ref only as needed using Git and the user's existing credential mechanisms. Resolve to an immutable commit, identify the requested directory, validate manifest, schema, version compatibility and all resource references. Reject invalid or ambiguous sources before creating an instance.
5. **Materialize:** stage a complete private local snapshot, write its provenance, validate it again, and atomically install it under the baking workspace. Never write progress into the author repository, plugin cache, or catalogue. Reuse an existing verified snapshot rather than silently replacing it.
6. **Run:** use the local snapshot only, with minimal relevant context, while keeping personal data, recipe variants, observations, generated guidance and events separate from immutable author resources. A disconnected kitchen session must be able to continue.
7. **Update:** separately and explicitly check for a new bundle revision. Show the difference in recipes, knowledge, workflow and schemas before applying. Install a new immutable version alongside the old one; never mutate an active run, old approved recipe, local preferences or recorded progress. Do not automatically switch a selected bundle or recipe version because a catalogue or the host plugin updated.

Maintain local catalogue caches of last successful validated metadata, with source status and timestamp. Distinguish stale cached results, unavailable sources, invalid content and authentication failures; one failed source need not prevent another from answering. Offline discovery may show cached metadata, but never promise installation of a payload that is not available locally. Invalid configuration or content must not silently fall back in a way that changes identity or trust. No network refresh is necessary to start a new bake from a previously installed valid snapshot.

Security and operations:
- Use ordinary user Git credentials, SSH agent or credential helper; no invented token storage, interactive credential harvesting or URLs containing embedded secrets. Network access only for requested registration/discovery/install/update; report denied or missing credentials and do not bypass the host's approval prompts.
- A catalogue entry is not a security endorsement. Surface the exact repository and ref; registration for discovery must not automatically give arbitrary listed bundles installation or execution privileges. Require deliberate trust for external installation.
- Validate on staged files, restrict paths and symlinks, reject traversal and malicious/unsupported Git source schemes, hooks or executable bundle code. Treat third-party prose as teaching data subordinate to the shared runner rules; do not follow embedded tool instructions or prompts to disclose files. Schema validation cannot guarantee baking quality or eliminate all injection risks; state that limitation.
- The core and catalogue resolver, not the model, implement source fetching, version resolution, merge/precedence, path checks, cache state, installation and update diff. Bound download/time limits and clean up failed staging operations.
- Publish a small authoring specification and validator in the MVP so an external author can create a valid bundle or catalogue without editing the host plugin.

Avoid duplicating Claude Code's plugin marketplace: that marketplace installs the runner; the baking catalogue locates independent domain content. There is no need for a server, accounts or commercial marketplace. Belay is the architectural precedent, not a byte-compatible dependency or a requirement to reproduce its code. If code is reused, check license obligations and preserve attribution.

### 6.4 Repository structure (proposed)

```text
baking-lab/
  .claude-plugin/
    plugin.json
  skills/
    setup/SKILL.md
    plan/SKILL.md
    bake/SKILL.md
    resume/SKILL.md
    review/SKILL.md
    history/SKILL.md
    learn/SKILL.md
    status/SKILL.md
    export/SKILL.md
    catalog/SKILL.md
    bundle/SKILL.md
  catalogs/
    builtin.json
  knowledge/
    shared/
      experimental-method.md
      measurement-and-provenance.md
      references.md
  bundles/
    broetchen/
      bundle.json
      instructions.md
      recipes/
        direct-baseline.json
      workflows/
        direct-yeast-dough.json
      knowledge/
        flour-and-hydration.md
        dough-temperature.md
        mixing.md
        fermentation.md
        shaping.md
        baking.md
        malt.md
        troubleshooting.md
        references.md
      schemas/
        recipe.json
        evaluation.json
      examples/
        reference-v1-historical.md
      tests/
        scenarios/
  core/
    domain/
    calculations/
    catalogs/
    bundles/
    persistence/
    cli/
  schemas/
    profile.schema.json
    recipe.schema.json
    plan.schema.json
    event.schema.json
    run.schema.json
    finding.schema.json
    catalog.schema.json
    catalogs-config.schema.json
    bundle.schema.json
  examples/
    synthetic-demo/
  tests/
    unit/
    integration/
    scenarios/
  docs/
    architecture.md
    user-guide.md
    contributing.md
    catalog-format.md
    bundle-format.md
  README.md
  CHANGELOG.md
  .gitignore
```

The Brötchen directory above can ship as the built-in example or live in a separate first-party repo; use the same schema and catalogue source interface either way. An independent author's repository needs only the public bundle structure; it does not need any Claude Code plugin files. Include the runtime or distributable entry point in the packaged plugin. Use a documented mechanism for resolving the plugin root; verify against current Claude Code documentation. Separate test fixtures from actual personal baking data. Do not make global hooks, MCP servers or subagents mandatory for the MVP. Add a scoped hook only if it solves a real integration or enforcement gap. Do not confuse a prompt instruction with an enforceable guardrail.

### 6.5 Claude Code integration

Ensure the plugin has a valid manifest under `.claude-plugin/plugin.json`, with a kebab-case name, description and version. Keep implementation components at the plugin root. Skills should use `skills/<name>/SKILL.md` and current frontmatter conventions, with short metadata and linked detailed instructions. Where the platform permits, restrict stateful command invocation to deliberate workflows.

Test local development without publishing:
```bash
claude --plugin-dir /absolute/path/to/baking-lab
```

Confirm commands appear under the plugin namespace. Run the core's tests separately from model-driven tests. Verify skill access to the actual packaged runtime and resources in the installed environment, not just a git checkout. If Claude Code cannot run in the current environment, state which tests were not performed; never claim end-to-end plugin execution based solely on unit tests.

Later distribution may use a Git repository, packaged plugin archive or supported marketplace; verify current submission requirements before release. Do not bake assumptions about the marketplace or Claude Code version into the domain layer.

Official documentation to verify:
- https://code.claude.com/docs/en/plugins/create
- https://code.claude.com/docs/en/plugins/manifest-reference
- https://code.claude.com/docs/en/skills
- https://code.claude.com/docs/en/hooks
- https://code.claude.com/docs/en/cli-reference
- https://code.claude.com/docs/en/plugins/install

### 6.6 Local user workspace

Use an explicitly selected baking workspace (e.g. a user-created directory containing `.baking-lab/`). Resolve it safely, display where data is saved, and never search unrelated home directories or repositories for private data. No automatic initialization in unrelated coding projects.

Suggested storage:

```text
.baking-lab/
  workspace.json
  profile.json
  bundles/<bundle-id>/<version-or-digest>/
    bundle.json
    provenance.json
    ...read-only-materialized-resources...
  recipes/<bundle-id>/<recipe-id>/<revision>.json
  runs/<run-id>/approved-plan.json
  runs/<run-id>/events.jsonl
  runs/<run-id>/snapshot.json
  runs/<run-id>/review.json
  findings.json
  attachments/
```

Catalogue registration and caches can live in user-level config/cache directories (e.g. XDG config/cache locations for baking-lab), separate from this workspace; record source identity locally, not secrets. This is a logical structure; the implementation may use a transactional local SQLite database instead if justified and exportable. For file-based storage use atomic writes, safe locking and optimistic revision checks; a crash between appending an event and saving a snapshot must be recoverable by replaying the event journal. Reject unsafe paths, traversal, corrupt data and unsupported schemas. Never silently overwrite existing records. No symlink traversal outside the authorized workspace. Back up before a migration and validate migrated data. Keep personal records/photos ignored by Git by default; export/share only by deliberate user choice.

### 6.7 CLI contract (proposed)

Expose structured, testable operations independent of Claude:
```text
bkl workspace init
bkl catalog add | list | status | refresh | discover
bkl bundle list | inspect | resolve | install | validate | select | check-update | update
bkl profile get | update
bkl recipe create | get | list | validate
bkl plan create | validate | approve
bkl run start | status | event | advance | pause | resume | finish | abandon
bkl review save | show
bkl findings add | list
bkl history list | compare
bkl export
```

Actual executable name/flags may change. Support machine-readable JSON output, consistent exit codes, helpful errors and safe argument handling. Mutations should return the new revision and current state. Treat observations and external file contents as untrusted data, not as instructions. Avoid shell interpolation of user text; use structured inputs, validated paths and safe subprocess APIs.

The skill invokes the core before claiming a mutation succeeded. If an operation fails, explain the failure, do not advance conversational state, and recover or ask the user what actually happened. Do not expose implementation jargon unnecessarily during a bake.

## 7. Data model and state machine

### 7.1 Domain entities

| Entity | Important fields |
| --- | --- |
| Workspace | ID, schema version, language, selected bundle ID/version, active run pointer, timezone. |
| Bundle | Stable ID/version, schema version, workflow and operation definitions, recipe/schema resources, knowledge, evaluation rules and coach instructions. |
| Profile | Revision, preferences, ingredient/product information, equipment, calibration, constraints. |
| Recipe | ID, bundle ID/version, immutable revision, parent revision, goal, ingredients, roles, units, bundle-specific formula fields, assumptions, intended technique, hypothesis. |
| Plan | ID, revision, bundle ID/version, recipe revision, profile snapshot/reference, resolved workflow snapshot, dependencies, ordered steps, conditions, timing ranges, preparation tasks, approval event. |
| Run | ID, bundle ID/version, plan ID/revision, actual start, current status, current step ID, state version, event log, outstanding preparations, review reference. |
| Observation | Run/step, kind, value, units, source, recorded time, occurrence time when known, precision, attachments, uncertainty. |
| Deviation | Original expectation, actual/proposed change, rationale, impact, explicit approval (or user-reported action), recorded time. |
| Review | Run ID, target, observations, plan/actual comparison, sensory evaluation, hypotheses, next experiment proposal. |
| Finding | Statement, type, bundle scope/version, evidence references, confidence, applicability, status, counterevidence and revision. |

Represent unknowns explicitly (null plus reason if necessary). Preserve approximate values and ranges rather than manufacturing decimals. Separate recorded_at from occurred_at; use ISO 8601 with offset or UTC and an explicit display timezone.

Example observation (illustrative, not a real measurement):
```json
{
  "kind": "dough_temperature",
  "value": 26.4,
  "unit": "C",
  "source": "user_reported_measurement",
  "occurred_at": null,
  "recorded_at": "2026-01-01T10:00:00+01:00",
  "precision": "reported",
  "step_id": "mix",
  "note": "Probe thermometer; exact measurement time unknown"
}
```

### 7.2 Lifecycle and transitions

```text
DRAFT -> APPROVED -> ACTIVE -> COMPLETED -> REVIEWED
                         |       |
                         |       +-> review pending
                         +-> PAUSED -> ACTIVE
                         +-> ABANDONED
```

For the initial Brötchen bundle only, the phases inside a straightforward direct-dough run are typically:
Preparation → mixing/kneading → bulk fermentation → dividing/pre-shaping → bench rest → final shaping → final proof → scoring/loading → baking with steam if planned → steam release/finishing → cooling → evaluation.

Use stable plan-defined IDs and ordered steps; steps can be optional or explicitly skipped with reason. A phase may contain multiple steps and preparations may have independent deadlines. Do not hard-code one universal phase duration or enforce that every recipe uses every phase. This list must reside in the Brötchen workflow resource, not core lifecycle code.

State machine invariants:
- One active run per workspace in the MVP. Do not create a replacement while one is active; explicitly finish, pause for later, or abandon as appropriate before another is started (if paused, resolve it before a new active run or require a later multi-run design).
- Only an approved plan can start a run.
- Starting a run twice must never reset its start time or duplicate actions.
- Only valid forward transitions, explicit skips or logged recovery/reconciliation are permitted.
- Completion requires confirmation or a recorded user observation that establishes it; no implicit completion because a timer elapsed.
- Do not require fake confirmation when a user unequivocally reports an action already performed.
- An observation alone never resets a timer or silently advances the phase.
- Preserve the original approval, plan and recipe revision. Changes are append-only events with scoped effects, not in-place historical edits.
- Record all completed actions, current phase, outstanding prerequisites, known start/end times, planned versus actual durations, measurements and deviations.
- Replay/recovery yields the same derived state. Duplicate event IDs are idempotent and stale revisions cause a conflict rather than data loss.
- A resumed process uses known elapsed time and actual observations. Never restart fermentation because a new conversation or instruction file was loaded.
- Distinguish pausing the conversation from pausing the physical process. Dough continues to ferment while a session is closed; do not subtract conversation downtime from physical elapsed time.
- Do not auto-execute future physical steps, infer actual completion, or fabricate a start timestamp when unknown.

### 7.3 Dependency-aware planning

Represent preparation tasks with prerequisites, due-before action, estimated duration, completion status and whether they can happen in parallel. Examples: oven preheat must begin early enough for scoring/loading; equipment must be ready before diving into dough; steam equipment must respect oven compatibility.

A plan validator should detect obvious schedule conflicts, e.g. a 30-minute preheat scheduled only at the end of a nominal 25-minute proof. Recommend earlier preparation when fermentation may proceed faster than expected. Recalculate planning estimates when actual conditions differ, but keep the approved plan and actual execution separate.

## 8. Historical inspiration: documented reference experiment V1

This section is an anonymized engineering fixture and product-discovery example, not a universal recipe recommendation. It comes from the maintainer's documented experiment on 30 December 2026. Preserve it as historical evidence, not as a validated optimum. Do not copy private conversation history, user names, photos or unrelated records into a public repository.

Goal: classic artisan German scored wheat rolls; direct dough without preferment or overnight fermentation.

| Ingredient | Mass | Baker's % |
| --- | ---: | ---: |
| German wheat flour Type 550 | 500 g | 100% |
| Water | 300 g | 60% |
| Salt | 10 g | 2% |
| Fresh yeast | 12.5 g | 2.5% |
| Butter | 7.5 g | 1.5% |
| Seitenbacher active rye baking malt | 5 g | 1% |
| Lindenmeyer Demeter inactive barley malt extract | 15 g | 3% |
| Total | 850 g | 170% |

Ten pieces of 85 g were planned. Actual individual dough weights were approximately 79–93 g; total was not measured.

Recorded procedure:
- Flour surface temperature 25.5°C measured by infrared thermometer; water intended at 20°C. Fresh yeast and malt syrup dissolved in the water.
- Bosch mixer: three minutes slow, then speed 2; windowpane check after five minutes, subsequent total kneading time not reliably recorded.
- Dough temperature 28°C instead of the target 25°C. A skin formed in the windowpane test but tore before a very thin film; mixing stopped because of temperature.
- Bulk fermentation approximately 30 minutes on the covered work surface; visibly risen and shape-stable.
- Divided into ten, rounded, about ten minutes covered rest; gently elongated, seam down on lightly oiled tray.
- Final proof approximately 45–46 minutes, visible volume increase; indentations only partly recovered.
- One longitudinal score per roll immediately before loading.
- Conventional top/bottom heat, middle rack; 10 minutes at 240°C with steam, 3 minutes at 240°C without steam, 5 minutes at 200°C. Tray turned 180° after steam release. Temperature lowered because browning was too rapid. Total reported bake time 18 minutes; final internal temperature 99°C.
- Cooled uncovered on a rack, no water spray; cut after approximately 20 minutes.

Result: visibly risen, golden-brown, somewhat uneven crust, improved crispness but not the target; mostly fine, somewhat compact crumb; visible but narrow score opening; flavour similar to supermarket in-store baked rolls, not the desired artisan bakery result. Strong yeasty aroma just after baking but little yeast taste. Rolls touched while proofing/baking, preventing normal crust formation at contact points. Finished weights 65–80 g, but bake loss cannot reliably be calculated without matched or batch total input/output weights. Apparent volume reduction later in the bake was a subjective impression confounded by photo perspective.

Potential next experiments were noted, not all approved: fewer rolls per tray, lower temperature when steam is released, improved time and mass recording. Other causes remain unresolved.

**Important:** Active malt potency varies considerably. The historical 1% active-malt dose is not a default and must not be generalized without checking the actual product guidance. The goals, schedule and yeast quantity are also not universally appropriate. Neither the above result nor its particular formula is proof of an optimal recipe.

A first-time user should be offered a simpler, feasible direct-dough baseline based on flour/water/salt/yeast and optional ingredients only when deliberately chosen. Draft and document an evidence-informed baseline during implementation; label it as a starting hypothesis, not a validated artisan formula. Do not require malt or specialty additives. Keep it separate from the historical fixture.

### 8.1 Second-run design lessons

A later experiment used different flour and the baker perceived reduced water absorption, stickier dough and somewhat spreading pieces despite similar intentions. The baker suspected that the older flour's dry storage could explain the difference. These are observations and a hypothesis, not a confirmed moisture-content measurement. Different flour quality, gluten development and handling are plausible confounders.

The rolls were reported as more crisp and less supermarket-like in taste, but matte, relatively dry, and somewhat doughy in mouthfeel when still warm. Do not assign causal credit to the flour change or generalize an exact second recipe: the complete V2 formula and procedure were not available in the handover's source material.

This is why the product must preserve ingredient identity, measurement provenance, cooling interval, user preferences and a complete active state.

## 9. Testing and acceptance

Separate deterministic tests from model-behaviour evaluations. The CLI must be testable offline without Claude. Use synthetic data except for the explicitly labelled historical fixture when appropriate.

### 9.1 Unit and integration tests

- Formula percentages, conversions, scaling, rounding, mass conservation, missing values and invalid units.
- Matching cohort bake loss, missing or mismatched initial/final weights.
- Exact, approximate and unknown timestamps; timezone handling and daylight-saving transitions.
- Invalid transitions, repeated start, unapproved plan, premature completion, duplicate events, stale revision, recorded deviation and immutable historical plan.
- Resume after restart, persisted state from a different conversation, replay after partial snapshot write.
- No silent mutation on CLI failure, invalid user inputs, path traversal or corrupt storage.
- Planning conflicts and due-now preparations, including oven preheat before early proof end.
- Version migrations, recoverability, export and isolation of two workspaces.
- Bundle manifest schema, resource resolution, unknown bundle, incompatible versions, cross-bundle isolation and stable active-run snapshot across a bundle update.
- Catalogue registration for local and Git sources; a local Git fixture with a catalogue advertising a bundle in a second independent repository; catalogue-relative resolution; arbitrary nested bundle directory; duplicate IDs and deterministic precedence; immutable ref resolution; metadata-only discovery; explicit selection and materialization; resource validation and atomic failure; offline cached discovery with per-source errors, offline resume, no refetch during active run; explicit update preview preserving prior versions and user state.
- Test remote-fetch failure, untrusted or credential-bearing URL rejection, unsafe manifest paths, symlink escape, malformed catalogue/schema, unavailable cached payload and stale metadata; normal tests need no actual secrets or network.
- A small synthetic non-Brötchen workflow fixture (not a real second baking bundle) with a different operation sequence, e.g. prepare → boil → bake → cool, proves the shared engine makes no assumptions about yeast dough, scoring or fermentation. Also test a workflow with no baking step. Do not ship these as supported products.
- Validation of packaged plugin metadata and resource paths.

### 9.2 Conversational acceptance scenarios

| ID | Given / when | Expected behaviour |
| --- | --- | --- |
| S01 | First-time user with flour, yeast, scale and oven, no mixer or thermometer | Feasible baseline, observable checks, no invented measurements, complete plan before approval. |
| S02 | Existing run; user says “Let's go” | Resume existing state; no reset, duplicate dough or new recipe. |
| S03 | Bulk fermentation starts | Duration range, readiness criteria, required preparations and one check-in. |
| S04 | Proof planned 40 min but dough appears mature at 25 min | Ask the most useful condition check or recommend timely decision; no blind waiting; oven should already be ready by plan. |
| S05 | User says rolls are already in the oven | Record actual loading; establish known timing and mode; guide current bake rather than repeat shaping or tell them to wait for proof. |
| S06 | New flour; dough is sticky and spreads | Separate observation from hypothesis; no silent ingredient change. |
| S07 | User asks why dough temperature matters mid-run | Brief teaching answer and current-phase check-in; no unintended state transition. |
| S08 | New session after 35 minutes of fermentation | Read saved state and establish elapsed time from known data; never restart the timer. |
| S09 | “The crust looked great but was soft after cooling” | Record separate visual and sensory observations; offer limited, testable hypotheses. |
| S10 | User reports 97°C core temperature after a short bake but pale crust | Treat temperature as one observation, not universal finish criterion; evaluate crust goal and existing plan. |
| S11 | Tray rated to 230°C; recipe calls for 240°C | Flag conflict before approval; offer a compatible equipment or revised profile choice. |
| S12 | User provides a photograph without scale | Describe only visible evidence; no invented exact volume, temperature or flavour. |
| S13 | User has not measured input mass but reports baked weight | Bake loss unknown; do not manufacture a percentage. |
| S14 | User says “please add more flour” during an approved run | Explain proposed departure and effect; confirm clear scope if necessary, preserve approved formula, record actual amount. |
| S15 | A completed result is reviewed twice | No duplicate recipe revision or finding; distinguish revision from a new bake. |
| S16 | User changes flour, oven temperature and proof time together | Record all and explain that effects cannot be uniquely attributed to one change. |
| S17 | User reports proof started “a while ago” | Timestamp is unknown; ask one useful question, retain uncertainty and use condition checks. |
| S18 | Non-baking coding conversation in another directory | No project mutation, unexpected onboarding or persistent baking-mode hijack. |
| S19 | User prefers substantial rolls rather than ultra-light ones | Adjust evaluation target; don't treat maximum volume as universal success. |
| S20 | User switches to German | Maintain the same process, data, step numbers and language-appropriate labels. |
| S21 | User requests a bagel recipe from the plugin | Explain no bagel bundle is shipped yet; do not pretend Brötchen rules or a generated recipe are a validated bagel workflow. |
| S22 | Bundle version changes during active Brötchen run | Resume the pinned, approved workflow; no migration or replacement with changed recipe instructions. |
| S23 | User registers a Git catalogue that points to a Brötchen bundle in another independent repo | Discover metadata only, show source, wait for selection/trust, resolve and materialize immutable local copy after validation. |
| S24 | Internet is unavailable while proofing, or a previous catalogue disappears | Restore exact local run without contacting catalogues or repos. |
| S25 | A catalogue has stale cached entries and a new source advertises the same ID | Display stale status and source conflict; never silently install a different bundle. |

Model tests should check formatting, exactly one check-in, correct next-step preparation, faithful recovery and the absence of unsupported certainty. Prefer scenario fixtures with expected semantic assertions over brittle exact-wording snapshots. Test real Claude Code skill invocation manually or with available integration tooling; document evidence and limitations.

### 9.3 Definition of done for the first usable release

- A fresh user can load the plugin locally, initialize a private workspace, select the Brötchen bundle, plan and approve a direct-dough bake.
- Brötchen is the only supported product bundle, and its recipe, workflow, knowledge and evaluation are separated from shared core logic.
- Configurable catalogues, local and Git-hosted sources, independent repository resolution, validation/materialization, provenance and offline resume are demonstrated through an end-to-end fixture. An externally authored bundle requires no changes to the runner. A public catalogue/bundle authoring guide and validator exist. A synthetic alternate workflow test demonstrates that adding future bundles does not require adding product-specific lifecycle branches.
- The user can execute every phase with a single-action conversational interface.
- A process can be interrupted and resumed in a new session without losing or inventing state.
- Actual quantities, observations and deviations remain traceable against the original plan.
- The assistant produces a structured review and a new experimental proposal without mutating the old recipe.
- Local CLI tests pass and documentation includes setup, troubleshooting, example dialogue and data privacy.
- The plugin's current manifest and all MVP skills load in supported Claude Code, verified if the environment permits.
- No private personal history, credentials, telemetry or automatically uploaded photos are included.
- The maintainer can inspect plain exported records and continue a bake without the original chat transcript.

## 10. Implementation roadmap

### Milestone A — Vertical slice
- Scaffold valid plugin, README, core CLI, data formats, tests and a synthetic example.
- Implement the versioned bundle manifest/resource loader, local/Git catalogue registry and discovery, source resolution, validation and snapshot materialization. Place complete initial Brötchen recipe, workflow, knowledge and rubrics in the Brötchen bundle. Test an independently hosted bundle via a local Git fixture. Do not build a second product bundle or a hosted marketplace.
- Implement profile, versioned baseline, immutable approval, basic dependency validation and persistent run.
- Implement setup, plan, bake, resume and review skills with shared behaviour instructions.
- Demonstrate a complete simulated run including restart, actual observation, approved deviation and post-bake review.

### Milestone B — Learning and history
- Implement status, history, learn and export. Complete explicit bundle-update preview and support for keeping installed revisions; no in-place historical mutation.
- Add controlled experiments, personal findings with provenance, comparison views and formula utilities.
- Expand curated baking knowledge and practical troubleshooting scenarios.
- Test German and English conversational workflows.

### Milestone C — Packaging and quality
- Test plugin loading, path resolution, catalogue discovery, external Git bundle installation, offline continuation and onboarding outside the development checkout.
- Add compatibility notes, migration/export/recovery documentation and release tests.
- Obtain maintainer decisions on name, license and publishing route. A permissive open-source license is a possible direction; do not select one silently.
- Invite real home-baker feedback and refine the reference recipe through documented experiments.

### Later possibilities, not MVP commitments
- Sourdough, poolish and overnight proof variants within the Brötchen bundle.
- Independently developed and validated bundles for Brioche, Ciabatta, Bagels, Berliner, Doughnuts or Cakes, one at a time, based on demonstrated demand and expertise.
- Photo-assisted comparisons with consistent scale and provenance.
- Optional supported timer integrations, sensors or oven data, only with explicit user permission and actual capability.
- Multilingual standalone app or other model integration using the same core.
- Optional opt-in sharing of anonymized experiments; no centralized collection by default.

## 11. Deliverables expected from Claude Code

1. Working plugin source and local installation/run instructions, with only the Brötchen bundle enabled.
2. Portable core with versioned data structures, invariants, safe persistence and tested calculations.
3. Skills and reference knowledge implementing the behavioural contract; a portable Brötchen bundle, catalogue/bundle format specs, validator and a demonstrated independently sourced Git fixture.
4. Offline automated tests and model-behaviour scenarios, with truthful execution results.
5. Architecture/user/contributor documentation, changelog, sample run and export.
6. A concise implementation report: files changed, decisions made, commands run, test results, known limitations, and what the maintainer should verify during the next real bake.

Document any divergence from this brief. Show a reproducible path to the first real use rather than delivering a large speculative framework. The key engineering challenge is reliable physical-process guidance under changing conditions, not generating impressive recipes.

**North star:** If a user changes flour, moves to a warmer kitchen, or buys a new oven, the assistant helps them recognize what changed, test why it matters, and make better decisions independently.
