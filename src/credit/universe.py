"""The coverage universe: large plcs that list in the US but are incorporated in Ireland.

These are the kind of multinationals a Dublin corporate bank covers. Irish
incorporation is not assumed: run.py checks each one against the SEC
submissions record (stateOfIncorporation == "L2") and drops any that fail.
Insurers, banks and other financials are left out because their credit
analysis uses different metrics (capital ratios, not leverage).
"""

UNIVERSE = {
    "MDT": 1613103,   # Medtronic - medical devices
    "ACN": 1467373,   # Accenture - IT services
    "CRH": 849395,    # CRH - building materials
    "SW": 2005951,    # Smurfit Westrock - packaging
    "ETN": 1551182,   # Eaton - power management
    "JCI": 833444,    # Johnson Controls - building technology
    "TT": 1466258,    # Trane Technologies - HVAC
    "ALLE": 1579241,  # Allegion - security products
    "STE": 1757898,   # STERIS - infection prevention
    "STX": 1137789,   # Seagate - data storage
    "JAZZ": 1232524,  # Jazz Pharmaceuticals
    "PRGO": 1585364,  # Perrigo - consumer health
    "LIN": 1707925,   # Linde - industrial gases
    "PNR": 77360,     # Pentair - water
    "NVT": 1720635,   # nVent - electrical
    "ADNT": 1670541,  # Adient - auto seating
    "TEL": 1385157,   # TE Connectivity - connectors
    "FLUT": 1635327,  # Flutter - online betting
    "ALKS": 1520262,  # Alkermes - biopharma
    "AON": 315293,    # Aon - risk and insurance broking (a service company, not an insurer)
}
