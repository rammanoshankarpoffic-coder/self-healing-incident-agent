# Third-party libraries and licences

Only free / open-source libraries are used. Each is installed from PyPI at setup time and is
not modified or redistributed by this repository.

| Library | Use | Licence |
|---|---|---|
| pydantic | Data models and validation (`src/schemas`) | MIT |
| Jinja2 | HTML report templates (`src/outputs`) | BSD-3-Clause |
| MarkupSafe (Jinja2 dependency) | HTML escaping | BSD-3-Clause |
| pytest | Test runner | MIT |
| detect-secrets (optional, not required) | Possible extra secret-scanning pass | Apache-2.0 |
| Presidio (optional, not required) | Possible extra personal-data detection | MIT |

Person A and Person B: add your own libraries (LLM client, git, etc.) and the model(s) with
their licence / terms of use as extra rows. Keep every row to: name, use, licence.

Original work: all code in this repository was written during the hackathon.
