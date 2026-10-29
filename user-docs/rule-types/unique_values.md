# `unique_values`

Checks that no two features of a Layer share a value of a field, such as an
identifier. Null values are either reported or ignored.

## Parameters

| Parameter | Required | Value |
| --- | --- | --- |
| `layer` | yes | The Layer the field belongs to. |
| `field` | yes | The field whose values must be unique. |
| `null_policy` | yes | `reject` to report every null value, or `ignore` to skip them. Null values are never duplicates of each other. |

Values are compared exactly, by their logical type and content: text is
case-sensitive, and real numbers compare by value.

## Prerequisites

A `unique_values` Rule requires the Layer from a `required_layers` Rule and the
field from a `required_columns` Rule. It provides nothing other Rules require.
Only one `unique_values` Rule may check a given field.

## Example

```yaml title="unique_values.yml"
--8<-- "user-docs/examples/rule-types/unique_values.yml"
```

[Download `unique_values.yml`](../examples/rule-types/unique_values.yml). The
four points of the sample Dataset have the distinct identifiers `P1` to `P4`,
so it gives a PASS.

## Findings

| Target | Emitted when | `details` |
| --- | --- | --- |
| feature: each feature holding the value | the value is held by more than one feature | `layer`, `field`, `observed_value` |
| feature: the feature holding the null | the value is null and `null_policy` is `reject` | `layer`, `field`, `observed_value` |

Every feature that shares a duplicate value gets its own Finding, so two
features with the same identifier give two Findings. `observed_value`
describes the value:

| Field | Value |
| --- | --- |
| `type` | The value's logical type, or `"null"` for a null value. JSON and UUID values are compared and reported as `string`. |
| `display` | The value as text, cut to at most 512 bytes. Binary values are shown in hexadecimal. |
| `truncated` | `true` when `display` was cut. |
| `byte_length` | The length in bytes of the value's canonical form: its `type`, a colon and its content. |
| `sha256` | The checksum of that canonical form, to tell apart values whose `display` was cut. |

When the feature has a valid geometry and its Layer a CRS, the Finding's
`diagnostic_geometry` is a point on it, so the duplicates can be found on a map.

A field whose source type has no logical type cannot be compared. The
Validation Run then ends in a Technical Failure instead of a Validation Result;
check the field with a [`field_types`](field_types.md) Rule to see its type.
