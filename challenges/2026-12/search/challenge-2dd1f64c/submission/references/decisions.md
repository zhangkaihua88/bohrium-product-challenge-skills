# Screening decisions

## Freeze a compact rubric

Use the question and the named study or evidence criteria. For example, population, exposure or method, intended outcome, and design. State how publication date and version are applied when the task cares about them. Keep two to five criteria where they cover the case. Retain each externally defined label in the final output.

- **Direct** studies the requested object and relationship with evidence appropriate to the task. A synonym or a translated title can qualify if the material supports the same concept.
- **Indirect** informs a method or mechanism or studies a nearby population without answering the main question. Record the difference. Keep it in the ranked shortlist when the case requests such references.
- **Irrelevant** has evidence of an out-of-scope object, question, or document type. A required mismatch can exclude a topically relevant record, such as a review when only original measurements qualify.
- **Undetermined** has insufficient or contradictory information for a firm label. A missing abstract, an unspecified population, or a pending full-text check belongs here when it affects eligibility.

Avoid a decision from title word overlap alone. Cite the text that supports the actual target, method, outcome, or hard exclusion. Distinguish participants or samples from things named in the introduction. When a source reports a negative or null outcome, evaluate its relevance using the question and design.

## Resolve identity and label conflicts

1. Preserve original IDs, metadata, source positions, version status, and existing labels. Normalize equivalent DOI formats, including the DOI resolver URL. Check contradictory identifiers, titles and author evidence before merging. Keep corroborated aliases together and record conflicting siblings. Equal titles alone only suggest a match.
2. Merge distinct preprint and journal DOIs only when supplied material supports a version relationship, such as a recorded relation or a source explicitly citing the other version. Prefer an eligible, directly relevant version of record where fit is comparable. Link same-study secondary reports without merging them unless the case specifies a study-level ranking.
3. Treat conflicting reviewer labels as evidence to examine. Resolve the decision using source evidence and the case rubric, identify what changed and why, and retain both opinions where relevant. If sources disagree on a dispositive fact, specify the required check and keep the uncertainty visible. Distinguish differences in version-specific eligibility from contradictions about the study itself. Record any version-specific reason separately from row identity. When the case explicitly selects a publication stage or uses its own tie-break, apply that in the final result.
4. Keep duplicates out of the unique shortlist while giving each input row a disposition and mapping. At the top-k boundary state whether ties are broken or included. Use independent tie-breaks from the task where given. A higher citation count, newer date, or venue name is useful only when explicitly relevant to the ordering.

## Record evidence and coverage

Prefer the original record fields or supplied local documents. Use a short exact fragment plus a source ID or DOI and a field, page, table, or line location. Record what the fragment supports. When it is a supplied summary, cite it as a summary. Qualify findings where only metadata is available. Keep contradictory dates or authors as observed and record which version or source supplies each.

Give counts over input records, unique groups, and selected groups separately. For unassessed rows, permissions, a failed query, and absent metadata, name what is affected and which checks are incomplete. If retrieval recall was requested, calculate it only against a declared denominator or known reference list. If the only material is a finite snapshot, document inputs, filters, hit IDs and omissions for each actual query. Judge rows that did not match the query too. Report omissions only against the known snapshot or other explicitly supplied denominator.

For a local comparison, lock the candidate pool, eligibility rubric, and top k. If independently reviewed labels are available, optionally compare Precision@k and graded nDCG@k. Use one canonical key per work and report denominators, unresolved rows, and the comparison method. A lexical baseline comparison does not estimate the platform's native Agent uplift.
