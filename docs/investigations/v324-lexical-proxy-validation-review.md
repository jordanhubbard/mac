# v324 lexical-proxy validation review

## Decision

The lexical trait proxy is **ineligible as character validation**. Its selected features
(`stop`, `claim`, and neighboring author-chosen terms) overlap the corpus construction
lexicon. Marker-deletion sensitivity therefore measures template dependence, not an
independent manifestation of character.

## Independent reproduction boundary

The immutable-input report records 696 aligned rows: 658 identical and 38 changed.
Within changed rows, the accepted cohort scores 1.0 without dry-wit markers and 0.5
without slogan markers, versus 0.0263 for the rejected cohort. Those rates do not rescue
the measure: removing `stop` collapses both structural rates to zero, while removing
`claim` cuts the accepted rate from 0.5 to 0.1316. The proxy is circular even where its
cohort separation is large.

## Replacement measure

A non-circular replacement must satisfy all of these conditions:

1. Labels come from independently labeled, held-out evidence rather than the two
   construction corpora.
2. The measure is preregistered before candidate outputs are inspected.
3. Features are non-lexical, or judgments come from blinded humans who do not know
   cohort direction.
4. Evaluation preserves aligned-pair dependence and reports a paired null.
5. Corpus separation remains explicitly distinct from human recognizability.

The checked-in punctuation/sentence-organization audit is a useful preregistered
non-lexical corpus measure and reports a paired-label-swap null, but it remains
descriptive corpus evidence. It cannot establish blind recognizability or the >=70%
human-attribution criterion. That claim remains unresolved.

No training, inference, sealed-artifact access, or corpus mutation was performed.
