# Hand classification (the answer key the code had to reproduce)

Made by Claude from the scraped site and the raw CRM export (`work/accounts_raw.json`) BEFORE the
matcher was written. Not independent of the code's author — Robert spot-checks against the CRM browser.

## Confident matches, no change (16)
Altoona · Bellhaven Gardens of Monroe (001U1750VLVJAGG1S5) · Ashland ("Health Care Center" vs "Healthcare Centre", cosmetic) ·
Sycamore Ridge ("of" vs "at", cosmetic) · Defiance · Goshen · Kalamazoo · Maplewood · Marion · Meadville · New Carlisle ·
Port Clinton (001UELXDAKFRKB8932) · Saline · Wooster · Grove City ("Rehab and" vs "Rehabilitation &", cosmetic) ·
Erie (001CVBBCSDM7YHN220) · Akron (rev 101,000 / AR 9,000, already under Bellhaven, no move) · Toledo · Arbors Dayton
(The code counts 16 "no change": Monroe, Port Clinton, and Erie are matches too but also have duplicates to retire.)

## Fixes on the right account (7)
| Account | Fix |
|---|---|
| Bellhaven of Ashtabula 001NXP9X46CWEPSLSV | street PO Box 517 → 3156 W Prospect Rd |
| Bellhaven of Portsmouth 001CF3LDWVRGL09P4F | zip 45626 → 45662 |
| Riverbend Manor Care Center 001RJU1X4NBWC1Q0G7 | rename → Bellhaven of Chagrin Falls |
| Chesterton Senior Commons 0013NUZQHQUEZ8DXEG | rename → Bellhaven of Chesterton |
| Sunny Acres Retirement Home 0017MN2JYAJBDS8WQZ | rename → Bellhaven Willow Creek |
| Cedar Trail of Zanesville 001H1JMVZWP46D5VUF | rename → Bellhaven of Zanesville (contact Dale Amato = site administrator) |
| Kettering survivor | rename → Bellhaven of Kettering |

## Wrong parent → re-parent directly, SOP allows (4)
| Account | From | Revenue / AR | Why direct |
|---|---|---|---|
| Bellhaven Crossings of Lima 001LGFPBJY4N9MB6KL | Harborview | 47,000 / 0 | no AR |
| Bellhaven Meadows of Findlay 001UKEFGADQ8YCZ4YM | none | 22,000 / 0 | no AR (only on home page, not directory) |
| Cedar Trail of Zanesville 001H1JMVZWP46D5VUF | Cedar Trail | 0 / – | no revenue |
| Kettering survivor | Harborview | 0 / 0 | no revenue |

## Wrong parent, SOP-protected → new account + chow link (2)
| Account | From | Revenue / AR |
|---|---|---|
| Bellhaven of Marietta 001A34WFSUYHCRBLFT | Cedar Trail | 51,250 / 3,800 |
| Bellhaven of Tiffin 001U6RW32TY0WSXZZB | Cedar Trail | 84,000 / 12,400 |

## Duplicates to retire (7) — all losers rev 0
| Facility | Keep | Retire |
|---|---|---|
| Owosso | 001EGU7BMJ942ZTRE6 (phone + admin Gloria Lambert match site) | 001QU150PM4Z15UA71 (move contact Tricia Lindqvist) |
| Monroe | 001U1750VLVJAGG1S5 | Cedar Trail of Monroe 0011AB44D05WLA9HTX, Monroe Gardens Care Center 00159PL81N38KM4FHM |
| Port Clinton | 001UELXDAKFRKB8932 | Harborview Nursing & Rehab of Port Clinton 001JD2MWRA74LTSN24 |
| Erie | 001CVBBCSDM7YHN220 | Harborview Shores of Erie 001BLYF02K97SZLZHH |
| Kettering (3313 Wilmington Pike) | Kettering Care Centre 001WR41PYNWXCAE2X4 | Kettering Nursing & Rehabilitation 0016KTS1UAWBRXS09J, Kettering Senior Campus 001B7XZAA3AFALS9GP |

## New accounts, nothing in CRM (4)
Amberly Manor, 4390 Darrow Rd, Hudson OH 44236 (NOT the Juniper "Amberly Manor" in Colorado Springs) ·
Bellhaven at Union Square, 118 Union Square Dr, New Albany OH 43054 (NOT Juniper's Union Square Senior Living at 240 Market St) ·
Bellhaven of Batavia, 2000 Hospital Dr 45103 · Bellhaven of Carlisle, 640 Walnut Bottom Rd, Carlisle PA 17015

## Under Bellhaven, not on the website (3)
| Account | Evidence | Action |
|---|---|---|
| Bellhaven of Sandusky 001SXSF4ELF0Z2LGDM | rev 130,000 / AR 5,200; Millstone Care of Sandusky 0017JP8Z1UQ763BVK3 at same address | chow_current_account → Millstone account, nothing else |
| Bellhaven Care Center of Alliance 00116ETS45BL7DTQP7 | rev 0, no contacts, no page, nothing else at address | Needs Review + note |
| Bellhaven of Coldwater 0016PVXH4B25HWR7QE | same | Needs Review + note |

Total: 7 fixes (5 renames + 2 address) · 4 re-parents · 2 CHOW+create · 7 duplicates · 4 creates · 1 CHOW link · 2 review = 27 proposals.
