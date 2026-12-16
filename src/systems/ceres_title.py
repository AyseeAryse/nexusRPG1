"""Read-only register of Ceres' existing industrial concessions.

Reuse the immutable cash journal: old saves need no migration and the register
never changes the operator, permits, geologic stock, or money on read.
"""

from collections import defaultdict

from . import ceres_treasury as treasury, mineral_market as mineral


class Register:
    """Collect only relevant journal entries during an existing statement scan."""

    def __init__(self, market):
        self.mineral = market[mineral.KEY]
        # Fixed charter terms are frozen in the campaign at installation.
        # Use the term only as an integrity check, never as evidence of payment.
        self.charter_price = treasury.state(market)["cfg"]["asset_value"]
        self.sites = {site["id"]: site for site in self.mineral["cfg"]["sites"]}
        self.permits = defaultdict(list)
        self.commissions = {}
        self.sales = defaultdict(dict)

    def include(self, key, row):
        bits = key.split(":") if key.startswith(("ceres:asset:", "ceres:survey:", "solar:mineral:")) else ()
        if len(bits) == 5 and bits[:2] == ["solar", "mineral"] and bits[4] == "permit":
            if bits[3].isdecimal() and bits[2] in self.sites:
                self.permits[bits[2]].append((int(bits[3]), key, row))
        elif len(bits) == 4 and bits[:2] == ["ceres", "survey"] and bits[3] == "commission":
            if bits[2] in self.sites:
                self.commissions[bits[2]] = (key, row)
        elif len(bits) == 5 and bits[:2] == ["ceres", "asset"] and bits[4] in ("dues", "seller"):
            if bits[3].isdecimal() and bits[2] in self.sites:
                self.sales[bits[2]].setdefault((int(bits[3]), key.rsplit(":", 1)[0]), {})[bits[4]] = (key, row)

    @staticmethod
    def _posted(entry, ref, payer, payee, amount):
        key, row = entry
        return (
            type(amount) is int and amount > 0 and payer != payee
            and row.get("id") == key and row.get("reference") == ref
            and not row.get("payer_external") and not row.get("payee_external")
            and row.get("payer") == payer and row.get("payee") == payee and row.get("amount") == amount
        )

    def rows(self):
        v = self.mineral
        result = []
        for sid, site in self.sites.items():
            rec = v["sites"][sid]
            holder = site["account"]
            origin = None
            if entry := self.commissions.get(sid):
                if self._posted(entry, entry[0], holder, treasury.SURVEY, site["permit"]):
                    origin = "commission"
            elif len(self.permits[sid]) == 1:
                _, key, row = self.permits[sid][0]
                if self._posted((key, row), key.rsplit(":", 1)[0], holder, mineral.PERMITS, site["permit"]):
                    origin = "permit"
            last = None
            valid = True
            for (day, ref), legs in sorted(self.sales[sid].items()):
                dues = legs.get("dues")
                seller = legs.get("seller")
                if not dues:
                    valid = False
                    break
                buyer = dues[1].get("payer")
                debt = dues[1].get("amount")
                payout = seller[1].get("amount") if seller else 0
                if (not buyer or buyer in (holder, treasury.FUND)
                        or not self._posted(dues, ref, buyer, treasury.FUND, debt)
                        or (seller and (not self._posted(seller, ref, buyer, holder, payout)
                                        or seller[1]["minute"] != dues[1]["minute"]))
                        or debt + payout != self.charter_price):
                    valid = False
                    break
                # Amounts are what changed hands, not today's ask or estimated reserves.
                last = {"day": day, "price": debt + payout}
                holder = buyer
            if not (valid and holder == treasury.owner(site, rec) and (rec["permitted"] or last is None)):
                evidence = "unreconciled"
                last = None
            elif last is not None or (origin and rec["permitted"]):
                evidence = "recorded"
            else:
                evidence = "historical_unknown" if rec["permitted"] else "not_admitted"
            result.append({
                "name": site["label"], "evidence": evidence,
                "status": ("выработан" if not rec["remaining"]
                           else "приостановлен" if rec.get("suspended") or sid in v["paused_sites"]
                           else "допущен" if rec["permitted"] else "нет допуска"),
                "remaining_lots": rec["remaining"], "initial_basis": origin if rec["permitted"] else None,
                "last_transfer": last,
            })
        return result
