# `field_types`

Checks that a field has the expected logical type. GeoLint maps each source
field type of a GeoPackage or Shapefile to one logical type, so one contract
describes both formats.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer the field belongs to. |
| `field` | yes | The field to check. |
| `expected_type` | yes | One of `boolean`, `integer`, `real`, `string`, `date`, `time`, `datetime` or `binary`. |

A GeoPackage field with a JSON or UUID subtype has neither of these types, so it
fails every `expected_type`, including `string`.

## Prerequisites

A `field_types` Rule requires the Layer from a `required_layers` Rule and the
field from a `required_columns` Rule. It provides nothing other Rules require.
Only one `field_types` Rule may check a given field.

## Example

```yaml title="field_types.yml"
--8<-- "user-docs/examples/rule-types/field_types.yml"
```

[Download `field_types.yml`](../examples/rule-types/field_types.yml). The
`line_id` field of the sample Dataset holds text, so it gives a FAIL with one
Finding:

```json
--8<-- "user-docs/examples/rule-types/field_types.finding.json"
```

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| field: the checked field | the field's logical type is not `expected_type` | `layer`, `field`, `expected_type`, `actual_type`, `actual_source_type` |

`actual_type` is the field's logical type, or `null` when GeoLint has none for
its source type. `actual_source_type` is the type as the source format declares
it, with its `name` and `subtype`.
