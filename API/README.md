# Lighting history script

The [API contract](contract.schema.json) defines both operations, their full state
payloads, responses, errors, and exit codes. It includes a complete example request.

Use Python 3.11 or later and install the packages in `requirements.txt`. From the
repository root, these PowerShell commands record the example observation and
then estimate living-room lux at a different couch-light brightness.

```powershell
$request = (Get-Content -Raw API/contract.schema.json | ConvertFrom-Json).examples[0]
$request | ConvertTo-Json -Depth 6 | python lighting.py

$request.operation = 'evaluate'
$request.state.wled_lights.Couch.brightness = 255
$request | ConvertTo-Json -Depth 6 | python lighting.py
```

The script keeps `db.sqlite3` and `model_state.npz` beside `lighting.py` and
serializes concurrent calls that use those files.
