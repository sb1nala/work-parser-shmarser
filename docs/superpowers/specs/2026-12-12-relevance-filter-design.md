# Relevance filtering

Improve the first proposed area: relevance of analytics/ML vacancies. Keep the
other proposed operational improvements separate. No language model or new API
calls are needed: use the description already provided by each source.

## Decisions

- Keep explicit seniority, excluded roles, experience, location and employment
  checks. Excluded roles apply to titles only; mentioning accountants in a data
  analyst's responsibilities must not exclude that analyst.
- Configure four optional keyword groups: data-role titles, ambiguous-role
  titles, analytical skills and analytical tasks. Matching uses the existing
  normalized Unicode word boundaries. Strip HTML from descriptions.
- A description confirms relevance only when it contains both a skill and an
  analytical task. A bare mention of Excel/Python is insufficient.
- Recognized data/ML/product/risk analyst titles remain accepted without a
  description. Generic analyst titles without evidence remain accepted with a
  relevance_unknown warning. Ambiguous finance/HR/marketplace titles require
  evidence from a data-role title or description. Explicit accountant titles
  are excluded even if SQL appears in their description.
- Missing optional groups retain the old behavior for old configurations.
- Re-evaluate known postings on subsequent successful fetches, including revived
  postings. Preserve user status, notification history and first-seen time. If a
  posting changes verdict inside a cross-source merged vacancy, detach it into
  its own vacancy; do not overwrite the other source's verdict. Keep the latest
  raw response. Do not send previously notified vacancies again on re-filtering.
- When split decisions converge, rejoin compatible cross-source vacancies and
  reconcile notification history. Conflicting non-default owner statuses stay
  separate; copy already-sent history so convergence does not broadcast again.
  Same-verdict updates refresh displayed fields and warnings from the latest
  posting consistently. A split immediately repairs the remaining vacancy's URL;
  its other representative fields refresh with that source's next fetch.
- No schema changes. Existing database entries are updated by normal successful
  source runs, never by rewriting the entire database from a partial response.

## Verification

Regression examples: accountant with SQL; marketplace operations with Excel;
real marketplace data analytics with SQL and experiments; data analyst working
with accountants; generic analyst with no description; HTML descriptions;
false substring matches; accepted-to-rejected and rejected-to-accepted updates;
cross-source split; user status and quiet-run history survive re-filtering.

Run the complete suite with warnings as errors, then compare the old and new
decisions on a full live hh fetch before deploying the small patch to the
existing main checkout. Preserve its other sources and local settings.
