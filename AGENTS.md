# Native DSH development checkout
Use native read/write/edit/pwsh and pytest. File tools are restricted to this checkout.
PowerShell commands use the existing P3 zero-capability AppContainer with Job limits.
Python, Node and pytest are available offline; do not install packages or access host files.
Use python -B -m pytest -p no:cacheprovider for focused tests.
Do not edit active services or claim tests imply Fluent success.
Fluent tools are plugins; real R/D/E operations require independent human authorization.
Never use Shell to connect Fluent or bypass its resource, identity and budget checks.
All simulation execution in this task is forbidden unless the human explicitly starts a later test.
