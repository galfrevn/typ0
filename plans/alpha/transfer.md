# Mission Alpha Internal Results Note

- Supplied examples are public synthetic. No protected data is identified or used.

- The live driver completed 3 teacher and 8 student sessions through the existing budgeted `b.submit` path. Receipt checks covered success, token counts, charges, Blood and register checks, exact headers, local confirmation and headless equality.

- Total cost summary from `r2-pilot.json` is 261,949 nanodollars and reported 0.000261944100 USD for the 11 live HTTP sessions. This covers 1,218 prompt tokens and 1,594 completion tokens.

- Student arm totals are F0 63,753 nanodollars for 4 runs and S 61,971 nanodollars for 4 runs. Local matching succeeded for 4 of 4 S arm cases.

- Prior accounting in the pilot adds 67,321 nanodollars for the aborted teacher run, giving 329,270 accounted nanodollars. The earlier separate header pilot cost 66,465 nanodollars including both arms and is not in that field. Adding it gives 395,735 known nanodollars across the supplied history.

- Headless means the real core executable is run in a temporary isolated home and work directory against a one-shot loopback gateway with a random token. The gateway enforces the approved prompt, one request, no tool use, no file changes and exact reply equality. Offline trials use a synthetic reply. Live student trials route that local gateway call to the budgeted external submit path.

- Transfer means teacher outputs are accepted only after exact header validation and used to build a temporary local synthesis library. That library remains frozen during student evaluation. S arm cases append a confirmation derived locally from it before separate external student requests. This is not model weight transfer or persistent provider-side memory.

- Limitations include 3 fixed synthetic teacher examples and 4 student tickets with two arms each, so there is no broad statistical claim.
