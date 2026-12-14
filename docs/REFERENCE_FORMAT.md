# Golden Reference format

Each project can contain any number of device configurations. New revisions are stored rather than overwriting prior records.

```json
{
  "schema": "panelsight.golden_reference.v1",
  "device_id": "BAR1",
  "device_type": "VMR",
  "reading_order": "right_to_left",
  "terminals": [
    {"terminal_id": "L1", "expected_ferrule": "-BAR1-L1", "side": "upper"},
    {"terminal_id": "L2", "expected_ferrule": "-BAR1-L2", "side": "upper"}
  ],
  "approved": false,
  "revision": 1
}
```

This illustration is not a validated ABB specification. Each row must be populated from an approved drawing. A database SHA-256 identifies the reference snapshot; the snapshot is also archived inside each inspection's golden_reference folder. The application does not infer physical electrical connections from left/right ordering alone.
