-- Peer ranking: where does each company sit against the other 19 on each credit ratio?
-- percent_rank() returns 0 for the weakest and 1 for the strongest company.
-- For "lower is better" ratios (leverage) the order is reversed.
WITH base AS (
    SELECT ticker, fy_end,
           debt_to_ebitda,
           CASE WHEN isinf(ffo_to_debt) THEN 999 ELSE ffo_to_debt END   AS ffo_to_debt,
           CASE WHEN isinf(focf_to_debt) THEN 999 ELSE focf_to_debt END AS focf_to_debt,
           ebitda_interest_cover,
           ebitda_margin
    FROM m
)
SELECT ticker, fy_end,
       percent_rank() OVER (ORDER BY debt_to_ebitda DESC)      AS pr_leverage,
       percent_rank() OVER (ORDER BY ffo_to_debt)              AS pr_ffo_debt,
       percent_rank() OVER (ORDER BY focf_to_debt)             AS pr_focf_debt,
       percent_rank() OVER (ORDER BY ebitda_interest_cover)    AS pr_interest_cover,
       percent_rank() OVER (ORDER BY ebitda_margin)            AS pr_margin,
       (percent_rank() OVER (ORDER BY debt_to_ebitda DESC)
        + percent_rank() OVER (ORDER BY ffo_to_debt)
        + percent_rank() OVER (ORDER BY focf_to_debt)
        + percent_rank() OVER (ORDER BY ebitda_interest_cover)
        + percent_rank() OVER (ORDER BY ebitda_margin)) / 5    AS peer_score
FROM base
ORDER BY peer_score DESC;
