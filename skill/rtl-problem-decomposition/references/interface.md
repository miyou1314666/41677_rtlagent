# Interface Normalization (Future Parser Guidance)

This is design guidance for a richer parser. The current deterministic host does
not implement the full normalization below; its supported grammar and limits are
defined in the parent `SKILL.md`.

## Extract the Public Contract

- Take the top name and port spelling from the supplied interface or statement.
  Preserve capitalization and declaration order.
- Apply an explicit one-bit default and each stated width exception. A prose
  list can define a complete interface without an HDL signature.
- Preserve range direction, such as `[0:7]`, and symbolic width expressions.
  If only a bit count is stated, retain that count. Record parameter defaults
  and legal domains separately.
- Determine direction, signedness and signal role from declarations and behavior.
  Extract reset polarity and synchrony from the actual reset description.
- Use the configured language's declaration semantics for HDL types. Record
  unresolved numeric interpretation in ambiguities when it affects behavior.
- Identify the requested portion of a larger circuit. Record surrounding
  connections and helper interfaces as requirements in their own namespace.

## Map Facts to the Existing Handoff

| Fact | Location |
| --- | --- |
| Top name and source | `design_top` |
| Ordered public ports | `ports` |
| Exact ranges and parameter relationships | `requirements`: `interface` or `data` |
| Parameter defaults and legal domains | `requirements`: `interface`, `data` or `boundary` |
| Reset, latency, enable and priority | `requirements`: `timing` or `control` |
| Required hierarchy or coding construct | `requirements` and a `structural` verification obligation |
| Conflicting or uncertain interface facts | `ambiguities` and affected requirement status |

Use the existing field types and enum values. Use `other` when a port's role is
unresolved. An uncertain signed interpretation needs an ambiguity record as well
as the Boolean field, so the handoff accurately represents what is known.

## Resolve Names and Examples

### Port Signedness and Numeric Meaning

`ports.signed` records the port's declared type. Record how its bits represent
numbers separately in data requirements. For example, an unsigned-declared
eight-bit port may carry a two's-complement value according to the statement.
Keep that declaration and record signed interpretation for the required operation.
Changing the port declaration and interpreting its value are different decisions.

For prose-only interfaces, use the stated type or the configured language's
applicable default. If the numeric meaning remains unclear and affects a required
result, record the question in `ambiguities` rather than treating the Boolean
field as a resolved answer.

When prose changes the capitalization of the sole matching declared signal,
retain its declared spelling and resolve the textual reference from context.
Keep distinct declared identifiers separate. Determine top identity independently
of helper names.

Separate an example's dimensions from the requested interface. An eight-bit
example may explain the priority direction of a four-bit encoder: preserve the
requested width and the rule illustrated by the example.

Check every port and structural restriction against its source. Use concise
clause or table-row labels where needed for traceability, and ensure dependency
IDs resolve within the handoff.
