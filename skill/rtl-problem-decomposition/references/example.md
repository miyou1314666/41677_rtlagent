# Target Decomposition Example (Not Current Host Output)

This invented task illustrates a desired richer decomposition and contains no RTL
solution. The current deterministic host emits one requirement and obligation
per nonempty prompt line and does not currently produce this semantic split.

## Input

Implement module Pick with unsigned inputs a[2:0], b[2:0], sel and unsigned
output y[2:0]. sel is one bit. The output is combinational: when sel is 0,
y equals a; when sel is 1, y equals b. Only binary input values are required.

## ProblemDefinition

```json
{
  "schema_version": 1,
  "status": "ready",
  "sources": {
    "problem": "present",
    "interface": "absent",
    "behavioral_evidence": []
  },
  "design_top": {"name": "Pick", "basis": "explicit", "source": "problem"},
  "ports": [
    {"name": "a", "direction": "input", "width": "[2:0]", "signed": false, "role": "data", "basis": "explicit"},
    {"name": "b", "direction": "input", "width": "[2:0]", "signed": false, "role": "data", "basis": "explicit"},
    {"name": "sel", "direction": "input", "width": "1", "signed": false, "role": "control", "basis": "explicit"},
    {"name": "y", "direction": "output", "width": "[2:0]", "signed": false, "role": "data", "basis": "explicit"}
  ],
  "classification": "combinational",
  "behavioral_evidence": [],
  "requirements": [
    {"id": "R1", "source_line": 1, "category": "interface", "requirement": "Use module Pick with the ordered unsigned ports and widths recorded above.", "source": "problem", "conditions": [], "dependencies": [], "status": "specified"},
    {"id": "R2", "source_line": 3, "category": "data", "requirement": "The required input domain is binary values.", "source": "problem", "conditions": [], "dependencies": [], "status": "specified"},
    {"id": "R3", "source_line": 3, "category": "behavior", "requirement": "y equals a.", "source": "problem", "conditions": ["sel = 0"], "dependencies": ["R2"], "status": "specified"},
    {"id": "R4", "source_line": 3, "category": "behavior", "requirement": "y equals b.", "source": "problem", "conditions": ["sel = 1"], "dependencies": ["R2"], "status": "specified"},
    {"id": "R5", "source_line": 2, "category": "timing", "requirement": "y responds combinationally to the current inputs.", "source": "problem", "conditions": [], "dependencies": ["R3", "R4"], "status": "specified"}
  ],
  "ambiguities": [],
  "retrieval_features": ["combinational"],
  "verification_obligations": [
    {"requirement_ids": ["R1"], "observable": "The module name and ordered port declarations match the specified interface.", "basis": ["problem"], "scope": "interface"},
    {"requirement_ids": ["R2", "R3", "R4", "R5"], "observable": "For binary inputs, y follows the selected three-bit input without waiting for a clock event.", "basis": ["problem"], "scope": "behavioral"}
  ]
}
```

The prose defines a complete interface, so an absent separate interface file
does not require an assumption. Empty evidence and ambiguity lists are valid.
The two selection conditions are kept separately and share the timing requirement.
The example states expected behavior; it does not report a verification result.
