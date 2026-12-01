"""Immutable public-market provenance and original simulated control identities."""

WINDOW = (1790784000000, 1793462400000)  # Taipei October; end exclusive
TOTALS = {
    'eligible_universe': 376,
    'frozen_assembly': 335,
    'missing_symbols': 41,
    'full_eligibility_keys': 129814,
    'unscored_keys': 5283,
    'last_unscored_E': 1791197400000,
}
PINS = {
    'eligibility': '9b535dca23342f19b3e19b093e4c959e0a763bf54aaba2ba0d973e2efc41c260',
    'assembly': '544610a8a6a9bb8d0ac98b13eca6f7510fd5b734e5c64e4c3271406795f749bb',
    'unscored': 'ed3e8c9fbb67a6579c1a1d84ea8d6d2e37e4679db24a2564c631344d8edc262b',
    'minute_index': 'c38254960be17aba44f5a3c9538168bb4717c81e24fd110d991ebf900e9da212',
    'warm15_index': '0dde0a159dac6ccfc334f6828742020eabeb82311be589a0e14e4d52cdfa5db5',
    'warm5_index': 'd2b55741d26770573ecd1338728c268cb3d1f65c88698203cd17847181d6f963',
    'unscored_keys': 'd2768b1d9714fb64d87cc0d10764e8c07d335643d6e66cdd7ddfcbf8520b9ff7',
    'signals': '517fab4330b2cfb808cc32af27dd20261c4a9aeca7e5afde5d329c1b6d9a296a',
    'fills': '5698bd5fde7277d5e6b1b605cc752cb64308aafe0b76c1c69d7ec2224a1bcbd1',
    'fields': '21c8f5f6b3decc6589e40538a0373a803d4f6d2747fbfcd9b13934d5dd16ccbf',
    'source_gate': '87c0dd7ec04a73cc4d5f5bac5f7b396907c178858e6fbf3ec3686bcb70da20c3',
}
CONTROLS = {
    'first_fill': ('AGTUSDT', 1790787000000, 65812, 0.024109, 317.3323016),
    'earliest_base_keep': ('NIGHTUSDT', 1790799900000, 42159, 0.03764, 317.372952),
    'same_symbol_flat_veto': ('NIGHTUSDT', 1791020700000, 0.05028, 0.05031, 0.05021),
}
