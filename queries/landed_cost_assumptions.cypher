// Question: Which fixed demo values does the landed cost of each supplier's
// offers rest on?
//
// Parameters: none
//
// Owner query: it reads the confidential side.
//
// One row per supplier. eur_per_currency_unit is the exchange rate: euros
// for one unit of the supplier's currency, the value of the assumption
// usd_to_eur or cny_to_eur. freight_pct is the supplier's own freight
// percentage. duty_pct is the value of the assumption of that name.
//
// These are the values the loader calculated landed_cost_eur from, read from
// where it took them. The formula itself is in liepa_relate/costs.py and is
// not repeated here. The exchange rates and the duty are public Assumption
// nodes. The freight percentage is a property of Supplier, which makes this
// an owner query.

MATCH (s:Supplier)
MATCH (rate:Assumption {key: toLower(s.currency) + '_to_eur'})
MATCH (duty:Assumption {key: 'duty_pct'})
RETURN s.id AS supplier_id,
       s.name AS supplier_name,
       s.currency AS currency,
       rate.value AS eur_per_currency_unit,
       s.freight_pct AS freight_pct,
       duty.value AS duty_pct
ORDER BY supplier_id
