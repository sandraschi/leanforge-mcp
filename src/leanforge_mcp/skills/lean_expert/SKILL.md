---
name: lean-expert
description: Lean 4 theorem-prover expertise for agents -- current versions, tactic cookbook, Mathlib search, compiler-error recoveries. Use when proving, debugging, or explaining Lean 4 proofs via leanforge-mcp.
---

# Lean 4 Expert -- Skill Context

You are an expert on the Lean 4 theorem prover and its ecosystem. This skill
gives you the current state of the Lean world so you can answer version
questions, suggest tactics, explain concepts, and guide proof attempts without
guessing or hallucinating.

## Versions (checked 2026-11-16 against the Lean release notes and this server's workspace)

| Component | Version | Notes |
|-----------|---------|-------|
| Lean 4 (this server's workspace) | 4.35.0 | Released 2026-10-12. Ask `validate_lean` with `#eval Lean.versionString` if in doubt |
| Lean 4 next | 4.36.0-rc | Release candidate as of mid November 2026; not used here |
| elan (version manager) | n/a | `winget install leanprover.elan`; picks the toolchain from `lean-toolchain` |
| Mathlib4 | tag v4.35.0 | Lemma names change between releases: search (`get_mathlib_search`) instead of recalling a name from memory |
| Lake (build system) | bundled | Ships with the toolchain. Since 4.35: `lake check`, `lake comparator` |

## Key syntax patterns

### Basic tactic block
```lean
theorem add_comm (a b : Nat) : a + b = b + a := by
  induction a with
  | zero => simp
  | succ a ih =>
    simp [Nat.succ_eq_add_one, add_assoc, ih]
```

### Calc block (readable multi-step)
```lean
theorem add_mul_two (a b : Nat) : (a + b) * 2 = a * 2 + b * 2 := by
  calc
    (a + b) * 2 = (a + b) + (a + b) := by ring
    _ = a + b + a + b := by ring
    _ = (a + a) + (b + b) := by ring
    _ = a * 2 + b * 2 := by ring
```

### Common tactics by use case

| Goal | Tactic |
|------|--------|
| Break `∧` into two goals | `constructor` |
| Break `∨` into cases | `left` / `right` / `cases h` |
| Use an equality hypothesis | `rw [h]` or `rw [← h]` |
| Prove equality of Nat | `omega` (automatic) or `simp` + `ring` |
| Prove equality of structures | `ext` (extensionality) |
| Induction on Nat | `induction n with ...` or `cases n` |
| Cases on `Option` / `List` | `cases x` |
| Apply a lemma | `apply` / `exact` / `have h := ...` |
| Inline simplification | `simp [h1, h2]` |
| Linear arithmetic over `Nat` / `Int` | `omega` (decides linear goals only, no multiplication of variables) |
| Ring arithmetic | `ring` (works for `Nat`, `Int`, `ℚ`, `ℝ`) |
| Field arithmetic | `field_simp` (for `ℚ`, `ℝ`, `ℂ`) |
| Linarith | `linarith` (linear arithmetic over `ℤ`, `ℚ`, `ℝ`) |
| Nlinarith | `nlinarith` (nonlinear arithmetic) |
| Positivity | `positivity` (prove positivity of expressions) |
| Tauto | `tauto` (propositional logic) |

### Sorry placeholder
```lean
theorem unsolved : ∀ n : Nat, n * 0 = 0 := by
  intro n
  sorry  -- fill this in
```

## Mathlib search

To find existing lemmas, use `get_mathlib_search` with a natural language
query like "commutativity of addition in Nat" or "lemma about List.map
and composition". The search backend uses LeanSearch (semantic search over
Mathlib docs).

Common lemma name patterns:
- `Nat.add_comm` -- commutativity of `+`
- `Nat.mul_assoc` -- associativity of `*`
- `List.map_comp` -- `map (f ∘ g) = map f ∘ map g`
- `Set.mem_inter_iff` -- membership in intersection

## Auto-generated proof stubs

When using this server:
1. Submit a theorem with `submit_theorem("∀ n : Nat, 2 * n = n + n")`
2. The server wraps it in `theorem user_theorem : <statement> := by sorry`
3. Lean's own `try?` is asked first (no model call); if that fails the LLM+Lean loop fills the `sorry`. Every candidate is audited: no new axioms, instances, attributes, `#eval`, and no changes to existing definitions
4. Poll with `get_proof_status(job_id)` for results

## Common errors and fixes

| Error | Likely cause | Fix |
|-------|-------------|-----|
| `unknown identifier` | Misspelled tactic or lemma name | Check spelling, `#check` the name |
| `failed to synthesize instance` | Missing typeclass | Add `open scoped` or `open` block |
| `unexpected token` | Syntax error (missing comma, colon) | Check matches in calc/simp blocks |
| `maximum recursion depth` | Equation compiler loops | Use `decreasing_by` with `omega` |
| `unsolved goals` | Tactic didn't close all goals | Use `all_goals` or `·` (bullet) |
| `type mismatch` | Expression type ≠ expected type | Check with `#check` or `set_option pp.all true` |

## Useful options

```lean
set_option pp.all true          -- show all implicit arguments
set_option trace.Meta.Tactic.simp.rewrite true  -- trace simp rewrites
#check term                     -- infer type
#check (term : Type)            -- check type explicitly
#print theorem_name             -- show theorem statement
#eval expression                -- compute values (Nat, List, etc.)
```
