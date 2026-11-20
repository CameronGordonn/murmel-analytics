-- A model call can only take money out of the wallet.
select * from {{ ref('stg_ledger') }} where kind = 'compute' and amount_usd > 0
