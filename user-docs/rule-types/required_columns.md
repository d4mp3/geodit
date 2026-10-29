# `required_columns`

Checks that a Layer has each listed field. `field_types` and `unique_values`
read a field only once a `required_columns` Rule has established that it
exists.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer to check. |
| `columns` | yes | A non-empty list of unique field names. |

## Prerequisites

A `required_columns` Rule requires the Layer from a `required_layers` Rule. It
provides the presence of each field it lists, which `field_types` and
`unique_values` Rules on that field require. Each field may be listed by only
one `required_columns` Rule, but the fields of one Layer may be split across
several. A Rule that lists only fields no `field_types` or `unique_values` Rule
reads may be `warning`; any other must be blocking.

## Example

```yaml title="required_columns.yml"
--8<-- "user-docs/examples/rule-types/required_columns.yml"
```

[Download `required_columns.yml`](../examples/rule-types/required_columns.yml).
The `lines` Layer of the sample Dataset has a `line_id` field but no `owner`
field, so it gives a FAIL with one Finding:

```json
--8<-- "user-docs/examples/rule-types/required_columns.finding.json"
```

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| field: the missing field of the Layer | a listed field is not in the Layer | `layer`, `field` |

One Finding is emitted for each missing field. Every Rule that reads a missing
field is not evaluated.
