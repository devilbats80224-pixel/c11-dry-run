"""Approved AKE sweep exit through real packaged evidence and dispatch.

Instrumented receipt and real native simulator passes are separate.
The latter keeps Freqtrade matching and SQLite trade/order persistence intact.
"""
from contextlib import ExitStack
from dataclasses import replace
from datetime import datetime, timezone
from tempfile import TemporaryDirectory
from types import SimpleNamespace as N
from unittest.mock import patch

from campaign_journal import CampaignJournal
from causal_bars import CausalBars, ClosedBar, FIVE, MINUTE
from causal_exit_basis import CausalExitBasis, Holding
from firstproof import should_exit
from freqtrade.enums import ExitType, MarginMode, TradingMode
from freqtrade.freqtradebot import FreqtradeBot
from freqtrade.persistence import Order, Trade, init_db
from c11_paper_exchange import C11PaperExchange
from live_signal_evidence import RuntimeRouteEvidence
from observer_store import ObserverStore
from route_worker import ArchivedRoutes

PAIR = 'AKE/USDT:USDT'
SYMBOL = 'AKEUSDT'
ENTRY = 1793474100000
TERMINAL = 1793484900000
QUANTITY = 64981.
RATE = .01163
HARD = .010933
WHY = 'WEAK_PROOF_ONLY_NEXT_OPEN'

# Final approved FIELDS: 94ea9feda917008957df44354ba75e0452377ab758ed3732189759d766d071d4
# Source SHA256: 37411d9e7e083852fb4d3a25f367a5df653d4c6151ec5274c8f3d5611abdc669
MINUTES = (
    (1793474100000, 0.011628, 0.01164, 0.011504, 0.011517, 4133913.0),
    (1793474160000, 0.011516, 0.011516, 0.011404, 0.011475, 3902129.0),
    (1793474220000, 0.011476, 0.011493, 0.011411, 0.011439, 3673756.0),
    (1793474280000, 0.011439, 0.011501, 0.011379, 0.011387, 3989566.0),
    (1793474340000, 0.011387, 0.011454, 0.011387, 0.011423, 2295531.0),
    (1793474400000, 0.011423, 0.011429, 0.011347, 0.011405, 3755858.0),
    (1793474460000, 0.011408, 0.011429, 0.011386, 0.011409, 2003720.0),
    (1793474520000, 0.011408, 0.011444, 0.011355, 0.011376, 2682577.0),
    (1793474580000, 0.011369, 0.011397, 0.01132, 0.011371, 4867390.0),
    (1793474640000, 0.011374, 0.011392, 0.011333, 0.011376, 3201916.0),
    (1793474700000, 0.011379, 0.011441, 0.01132, 0.011343, 5055646.0),
    (1793474760000, 0.011342, 0.011402, 0.011342, 0.011375, 2356053.0),
    (1793474820000, 0.011376, 0.01142, 0.011359, 0.0114, 3000987.0),
    (1793474880000, 0.011399, 0.011418, 0.011304, 0.011366, 2348778.0),
    (1793474940000, 0.011374, 0.011383, 0.011354, 0.011357, 1396200.0),
    (1793475000000, 0.011357, 0.011411, 0.011308, 0.011351, 4366434.0),
    (1793475060000, 0.011351, 0.01138, 0.01134, 0.011369, 1988334.0),
    (1793475120000, 0.011363, 0.011381, 0.011272, 0.011358, 8326784.0),
    (1793475180000, 0.011359, 0.011417, 0.011354, 0.011365, 3757808.0),
    (1793475240000, 0.011362, 0.011362, 0.011305, 0.011337, 2065144.0),
    (1793475300000, 0.011334, 0.011363, 0.01129, 0.011324, 3645967.0),
    (1793475360000, 0.011323, 0.011362, 0.011317, 0.011346, 1853635.0),
    (1793475420000, 0.011346, 0.011355, 0.0113, 0.011314, 1084367.0),
    (1793475480000, 0.011317, 0.011337, 0.011214, 0.011301, 6149233.0),
    (1793475540000, 0.011301, 0.011314, 0.011271, 0.01128, 1351707.0),
    (1793475600000, 0.01128, 0.011339, 0.011277, 0.011325, 1575816.0),
    (1793475660000, 0.011325, 0.011325, 0.011242, 0.011242, 3316461.0),
    (1793475720000, 0.011242, 0.011345, 0.011227, 0.011341, 4621021.0),
    (1793475780000, 0.011338, 0.011372, 0.011304, 0.011306, 2014860.0),
    (1793475840000, 0.011305, 0.011346, 0.0113, 0.011323, 2912349.0),
    (1793475900000, 0.011324, 0.01134, 0.011274, 0.011289, 1582565.0),
    (1793475960000, 0.011281, 0.011331, 0.011277, 0.011295, 1592693.0),
    (1793476020000, 0.011295, 0.011299, 0.011223, 0.01124, 4393635.0),
    (1793476080000, 0.011244, 0.011337, 0.01124, 0.011321, 2314302.0),
    (1793476140000, 0.01133, 0.011352, 0.011313, 0.011319, 1133015.0),
    (1793476200000, 0.011319, 0.01139, 0.011316, 0.011354, 2239494.0),
    (1793476260000, 0.011352, 0.011352, 0.011298, 0.011332, 2245203.0),
    (1793476320000, 0.011331, 0.011342, 0.011315, 0.011334, 1048003.0),
    (1793476380000, 0.011333, 0.011369, 0.011307, 0.011318, 2202729.0),
    (1793476440000, 0.011321, 0.011373, 0.011312, 0.011344, 1214187.0),
    (1793476500000, 0.01135, 0.011388, 0.011347, 0.011363, 1788824.0),
    (1793476560000, 0.011363, 0.011377, 0.011343, 0.011371, 819008.0),
    (1793476620000, 0.011371, 0.011396, 0.011357, 0.011374, 2049400.0),
    (1793476680000, 0.011373, 0.011443, 0.011354, 0.01137, 6206247.0),
    (1793476740000, 0.011365, 0.011402, 0.011362, 0.011386, 1170458.0),
    (1793476800000, 0.011384, 0.011386, 0.011301, 0.011336, 4169180.0),
    (1793476860000, 0.011339, 0.011345, 0.01114, 0.011203, 13220900.0),
    (1793476920000, 0.011201, 0.011258, 0.011201, 0.011249, 5378429.0),
    (1793476980000, 0.011246, 0.011284, 0.011221, 0.011241, 2490508.0),
    (1793477040000, 0.011242, 0.01128, 0.011241, 0.011265, 928072.0),
    (1793477100000, 0.011267, 0.01127, 0.011237, 0.011247, 1930482.0),
    (1793477160000, 0.011252, 0.011308, 0.011252, 0.01129, 2570533.0),
    (1793477220000, 0.011287, 0.011294, 0.011255, 0.011283, 2128336.0),
    (1793477280000, 0.011282, 0.0113, 0.011272, 0.011297, 1175840.0),
    (1793477340000, 0.011298, 0.011339, 0.011298, 0.011313, 1525340.0),
    (1793477400000, 0.011307, 0.011323, 0.011278, 0.011303, 2016787.0),
    (1793477460000, 0.011301, 0.011336, 0.01128, 0.01132, 1477771.0),
    (1793477520000, 0.011322, 0.011369, 0.011318, 0.011319, 1783882.0),
    (1793477580000, 0.011319, 0.011383, 0.011319, 0.011355, 1786229.0),
    (1793477640000, 0.011356, 0.011359, 0.011303, 0.011311, 1155225.0),
    (1793477700000, 0.011312, 0.011341, 0.011274, 0.011298, 1538123.0),
    (1793477760000, 0.011297, 0.011334, 0.011292, 0.011331, 987480.0),
    (1793477820000, 0.011332, 0.011377, 0.011323, 0.011348, 1196444.0),
    (1793477880000, 0.011347, 0.011359, 0.011313, 0.011328, 1418638.0),
    (1793477940000, 0.011331, 0.011352, 0.01132, 0.011338, 737359.0),
    (1793478000000, 0.011336, 0.011342, 0.011312, 0.011319, 1280183.0),
    (1793478060000, 0.011318, 0.011361, 0.011314, 0.011318, 1301086.0),
    (1793478120000, 0.011318, 0.011318, 0.01128, 0.011306, 1274717.0),
    (1793478180000, 0.011306, 0.011328, 0.0113, 0.011323, 903114.0),
    (1793478240000, 0.011324, 0.011339, 0.011284, 0.011289, 1355736.0),
    (1793478300000, 0.011286, 0.011316, 0.011252, 0.011286, 4114500.0),
    (1793478360000, 0.01129, 0.011334, 0.011282, 0.011317, 1121350.0),
    (1793478420000, 0.011315, 0.011338, 0.011293, 0.011293, 1229522.0),
    (1793478480000, 0.011294, 0.011316, 0.011288, 0.011298, 1911332.0),
    (1793478540000, 0.011297, 0.011297, 0.011273, 0.011287, 1165104.0),
    (1793478600000, 0.011286, 0.011304, 0.011186, 0.011222, 3646964.0),
    (1793478660000, 0.011224, 0.011231, 0.011112, 0.011161, 8580591.0),
    (1793478720000, 0.011162, 0.011177, 0.011054, 0.011089, 12024055.0),
    (1793478780000, 0.011086, 0.011173, 0.011054, 0.011143, 3706320.0),
    (1793478840000, 0.011142, 0.011168, 0.011102, 0.01111, 2936968.0),
    (1793478900000, 0.011109, 0.011124, 0.011065, 0.011122, 4892938.0),
    (1793478960000, 0.011121, 0.011122, 0.011053, 0.011104, 3037120.0),
    (1793479020000, 0.011105, 0.011112, 0.011062, 0.011091, 1741262.0),
    (1793479080000, 0.01109, 0.011115, 0.011062, 0.011109, 2337609.0),
    (1793479140000, 0.011106, 0.011117, 0.011077, 0.0111, 2181761.0),
    (1793479200000, 0.0111, 0.011132, 0.0111, 0.011124, 2768684.0),
    (1793479260000, 0.011123, 0.011123, 0.011083, 0.011084, 1866248.0),
    (1793479320000, 0.011085, 0.011118, 0.011071, 0.011089, 2176739.0),
    (1793479380000, 0.011089, 0.011098, 0.011064, 0.011069, 641784.0),
    (1793479440000, 0.01107, 0.011122, 0.011065, 0.01112, 1668828.0),
    (1793479500000, 0.011118, 0.011123, 0.011096, 0.011099, 2352204.0),
    (1793479560000, 0.011099, 0.01114, 0.011088, 0.011115, 1930937.0),
    (1793479620000, 0.011116, 0.011119, 0.01106, 0.011069, 3373096.0),
    (1793479680000, 0.011072, 0.011095, 0.011062, 0.011066, 1421239.0),
    (1793479740000, 0.011063, 0.01114, 0.011013, 0.011133, 6205501.0),
    (1793479800000, 0.011133, 0.011134, 0.011087, 0.011111, 3463273.0),
    (1793479860000, 0.011111, 0.011153, 0.011078, 0.011088, 4062973.0),
    (1793479920000, 0.01109, 0.011098, 0.011046, 0.011061, 2289575.0),
    (1793479980000, 0.011061, 0.011088, 0.011022, 0.011045, 4740204.0),
    (1793480040000, 0.011045, 0.01109, 0.011024, 0.011087, 2262056.0),
    (1793480100000, 0.01109, 0.011151, 0.01108, 0.01112, 3708867.0),
    (1793480160000, 0.011118, 0.011126, 0.011103, 0.011113, 754100.0),
    (1793480220000, 0.011113, 0.011125, 0.011107, 0.011115, 493196.0),
    (1793480280000, 0.011116, 0.011169, 0.011116, 0.011155, 1907353.0),
    (1793480340000, 0.011155, 0.011173, 0.011144, 0.011165, 548248.0),
    (1793480400000, 0.011167, 0.011261, 0.01116, 0.011256, 3465292.0),
    (1793480460000, 0.011254, 0.011288, 0.011222, 0.011242, 2984970.0),
    (1793480520000, 0.011242, 0.011262, 0.011213, 0.011243, 3076453.0),
    (1793480580000, 0.011244, 0.011277, 0.011222, 0.011255, 2465224.0),
    (1793480640000, 0.011252, 0.011273, 0.011246, 0.011256, 2717409.0),
    (1793480700000, 0.011255, 0.011349, 0.011224, 0.011308, 4818378.0),
    (1793480760000, 0.011308, 0.011317, 0.01127, 0.011276, 2565440.0),
    (1793480820000, 0.011276, 0.011282, 0.011231, 0.011251, 2328101.0),
    (1793480880000, 0.011248, 0.011252, 0.011217, 0.01123, 2149730.0),
    (1793480940000, 0.01123, 0.01126, 0.011219, 0.011234, 1695384.0),
    (1793481000000, 0.011237, 0.011325, 0.011234, 0.01131, 6917760.0),
    (1793481060000, 0.01131, 0.011325, 0.011275, 0.011319, 1520744.0),
    (1793481120000, 0.011317, 0.011317, 0.011285, 0.011301, 1118594.0),
    (1793481180000, 0.011303, 0.011345, 0.011292, 0.011309, 3351592.0),
    (1793481240000, 0.011306, 0.011312, 0.01129, 0.011293, 651822.0),
    (1793481300000, 0.011294, 0.011357, 0.011294, 0.011346, 3562173.0),
    (1793481360000, 0.011346, 0.01138, 0.01134, 0.011369, 2324095.0),
    (1793481420000, 0.011368, 0.011416, 0.01136, 0.011401, 2973684.0),
    (1793481480000, 0.011397, 0.011401, 0.011365, 0.011368, 1213687.0),
    (1793481540000, 0.011365, 0.011382, 0.011349, 0.01136, 1021978.0),
    (1793481600000, 0.01136, 0.011382, 0.01134, 0.011357, 2368815.0),
    (1793481660000, 0.011358, 0.011362, 0.011227, 0.011272, 8795480.0),
    (1793481720000, 0.011271, 0.011297, 0.011249, 0.01129, 2547753.0),
    (1793481780000, 0.01129, 0.011326, 0.011274, 0.011317, 914917.0),
    (1793481840000, 0.011316, 0.011346, 0.011307, 0.011338, 2038202.0),
    (1793481900000, 0.011334, 0.01137, 0.011313, 0.011362, 2142552.0),
    (1793481960000, 0.011361, 0.011371, 0.011341, 0.011341, 622133.0),
    (1793482020000, 0.01134, 0.011346, 0.011304, 0.011309, 793171.0),
    (1793482080000, 0.01131, 0.01131, 0.011132, 0.011237, 15877262.0),
    (1793482140000, 0.011236, 0.011244, 0.011178, 0.011191, 5324036.0),
    (1793482200000, 0.011191, 0.011214, 0.011181, 0.011186, 2495977.0),
    (1793482260000, 0.011186, 0.011204, 0.011176, 0.011188, 1334566.0),
    (1793482320000, 0.011191, 0.011203, 0.011181, 0.011196, 802979.0),
    (1793482380000, 0.011196, 0.011202, 0.011172, 0.011174, 1520177.0),
    (1793482440000, 0.011175, 0.011196, 0.011153, 0.011193, 1834916.0),
    (1793482500000, 0.011192, 0.01125, 0.01117, 0.011227, 3476395.0),
    (1793482560000, 0.011226, 0.011249, 0.01122, 0.011247, 776569.0),
    (1793482620000, 0.011244, 0.011253, 0.011224, 0.01125, 1124268.0),
    (1793482680000, 0.011246, 0.011268, 0.011245, 0.01125, 437061.0),
    (1793482740000, 0.011247, 0.011267, 0.011239, 0.01126, 911343.0),
    (1793482800000, 0.011262, 0.011286, 0.011244, 0.011251, 1539032.0),
    (1793482860000, 0.011251, 0.011284, 0.011251, 0.011269, 641368.0),
    (1793482920000, 0.011264, 0.011269, 0.01123, 0.011256, 580257.0),
    (1793482980000, 0.011253, 0.011281, 0.011247, 0.011275, 897518.0),
    (1793483040000, 0.011273, 0.011288, 0.01126, 0.011265, 720305.0),
    (1793483100000, 0.011265, 0.011268, 0.011239, 0.011246, 545066.0),
    (1793483160000, 0.011247, 0.011294, 0.011235, 0.011283, 2341870.0),
    (1793483220000, 0.011282, 0.011282, 0.011251, 0.011279, 886965.0),
    (1793483280000, 0.011281, 0.011281, 0.011254, 0.011278, 513552.0),
    (1793483340000, 0.011277, 0.011278, 0.011255, 0.011259, 594911.0),
    (1793483400000, 0.011259, 0.011259, 0.011204, 0.011205, 1397918.0),
    (1793483460000, 0.011205, 0.011214, 0.011191, 0.011192, 607993.0),
    (1793483520000, 0.011193, 0.011215, 0.011176, 0.011184, 1488333.0),
    (1793483580000, 0.011184, 0.011189, 0.011169, 0.011174, 627762.0),
    (1793483640000, 0.011173, 0.011193, 0.011154, 0.011193, 1829736.0),
    (1793483700000, 0.011193, 0.011193, 0.011164, 0.011167, 440651.0),
    (1793483760000, 0.011168, 0.011186, 0.011161, 0.011163, 968985.0),
    (1793483820000, 0.011165, 0.011186, 0.011143, 0.011184, 1763260.0),
    (1793483880000, 0.011181, 0.011188, 0.011161, 0.011175, 877208.0),
    (1793483940000, 0.011174, 0.011176, 0.011163, 0.011171, 259329.0),
    (1793484000000, 0.01117, 0.011208, 0.011163, 0.011189, 1624295.0),
    (1793484060000, 0.011189, 0.011254, 0.011189, 0.011237, 1547254.0),
    (1793484120000, 0.011235, 0.011267, 0.01123, 0.011248, 1391626.0),
    (1793484180000, 0.011249, 0.011312, 0.011245, 0.011305, 1358032.0),
    (1793484240000, 0.011305, 0.011378, 0.011303, 0.011355, 2177787.0),
    (1793484300000, 0.011356, 0.011396, 0.01135, 0.011363, 3528997.0),
    (1793484360000, 0.011362, 0.011366, 0.011277, 0.011335, 3723425.0),
    (1793484420000, 0.011337, 0.011337, 0.011268, 0.011292, 1775686.0),
    (1793484480000, 0.011293, 0.011308, 0.011262, 0.011283, 1141870.0),
    (1793484540000, 0.011287, 0.011298, 0.011255, 0.011261, 1434447.0),
    (1793484600000, 0.01126, 0.011267, 0.011251, 0.011255, 589654.0),
    (1793484660000, 0.011259, 0.011262, 0.011219, 0.011225, 1496293.0),
    (1793484720000, 0.011226, 0.011241, 0.011213, 0.01123, 657785.0),
    (1793484780000, 0.01123, 0.01125, 0.011225, 0.011242, 839786.0),
    (1793484840000, 0.011242, 0.011252, 0.011229, 0.011243, 588930.0),
    (1793484900000, 0.011242, 0.011252, 0.011185, 0.01122, 1998051.0),
)
# Source SHA256: c5444727eb4a7b1fc70658d6789df8d97e2be837d35244272469f076c7cc272c
FIVES = (
    (1793474100000, 0.011628, 0.01164, 0.011379, 0.011423, 17994895.0, 206398.856715),
    (1793474400000, 0.011423, 0.011444, 0.01132, 0.011376, 16511461.0, 187887.405607),
    (1793474700000, 0.011379, 0.011441, 0.011304, 0.011357, 14157664.0, 161072.36365),
    (1793475000000, 0.011357, 0.011417, 0.011272, 0.011337, 20504504.0, 232819.524939),
    (1793475300000, 0.011334, 0.011363, 0.011214, 0.01128, 14084909.0, 159213.848468),
    (1793475600000, 0.01128, 0.011372, 0.011227, 0.011323, 14440507.0, 163197.279149),
    (1793475900000, 0.011324, 0.011352, 0.011223, 0.011319, 11016210.0, 124291.812509),
    (1793476200000, 0.011319, 0.01139, 0.011298, 0.011344, 8949616.0, 101458.9587),
    (1793476500000, 0.01135, 0.011443, 0.011343, 0.011386, 12033937.0, 137059.881724),
    (1793476800000, 0.011384, 0.011386, 0.01114, 0.011265, 26187089.0, 294577.761506),
    (1793477100000, 0.011267, 0.011339, 0.011237, 0.011313, 9330531.0, 105275.91605),
    (1793477400000, 0.011307, 0.011383, 0.011278, 0.011311, 8219894.0, 93127.542759),
    (1793477700000, 0.011312, 0.011377, 0.011274, 0.011338, 5878044.0, 66593.873124),
    (1793478000000, 0.011336, 0.011361, 0.01128, 0.011289, 6114836.0, 69198.357287),
    (1793478300000, 0.011286, 0.011338, 0.011252, 0.011287, 9541808.0, 107755.216416),
    (1793478600000, 0.011286, 0.011304, 0.011054, 0.01111, 30894898.0, 344174.401488),
    (1793478900000, 0.011109, 0.011124, 0.011053, 0.0111, 14190690.0, 157367.691004),
    (1793479200000, 0.0111, 0.011132, 0.011064, 0.01112, 9122283.0, 101249.771447),
    (1793479500000, 0.011118, 0.01114, 0.011013, 0.011133, 15282977.0, 169440.021238),
    (1793479800000, 0.011133, 0.011153, 0.011022, 0.011087, 16818081.0, 186386.056636),
    (1793480100000, 0.01109, 0.011173, 0.01108, 0.011165, 7411764.0, 82495.29264),
    (1793480400000, 0.011167, 0.011288, 0.01116, 0.011256, 14709348.0, 165337.85815),
    (1793480700000, 0.011255, 0.011349, 0.011217, 0.011234, 13557033.0, 152717.799861),
    (1793481000000, 0.011237, 0.011345, 0.011234, 0.011293, 13560512.0, 153263.79437),
    (1793481300000, 0.011294, 0.011416, 0.011294, 0.01136, 11095617.0, 126071.604424),
    (1793481600000, 0.01136, 0.011382, 0.011227, 0.011338, 16665167.0, 188174.000249),
    (1793481900000, 0.011334, 0.011371, 0.011132, 0.011191, 24759154.0, 277855.431495),
    (1793482200000, 0.011191, 0.011214, 0.011153, 0.011193, 7988615.0, 89396.62587),
    (1793482500000, 0.011192, 0.011268, 0.01117, 0.01126, 6725636.0, 75526.75374),
    (1793482800000, 0.011262, 0.011288, 0.01123, 0.011265, 4378480.0, 49325.57371),
    (1793483100000, 0.011265, 0.011294, 0.011235, 0.011259, 4882364.0, 55001.47223),
    (1793483400000, 0.011259, 0.011259, 0.011154, 0.011193, 5951742.0, 66632.279825),
    (1793483700000, 0.011193, 0.011193, 0.011143, 0.011171, 4309433.0, 48132.138953),
    (1793484000000, 0.01117, 0.011378, 0.011163, 0.011355, 8098994.0, 91246.558372),
    (1793484300000, 0.011356, 0.011396, 0.011255, 0.011261, 11604425.0, 131393.851913),
    (1793484600000, 0.01126, 0.011267, 0.011213, 0.011243, 4172448.0, 46895.626758),
    (1793484900000, 0.011242, 0.011252, 0.011183, 0.01119, 5940358.0, 66602.413291),
)
# Source SHA256: 40d57dbd966964fdd242ddfbc010b8b49232b695d7b0b03141ee5217061e1c68
OI = (
    (1793475600000, '932686651.0000000000000000'),
    (1793477400000, '933128732.0000000000000000'),
    (1793479200000, '935154005.0000000000000000'),
    (1793481000000, '935469100.0000000000000000'),
    (1793482800000, '937620890.0000000000000000'),
    (1793484600000, '932429307.0000000000000000'),
)

from pathlib import Path
if Path('/c11-history-public').is_dir():
    from ake_native_archive_tape import market_window, quantity_at
    def public_window(tf, original, width, include_quote):
        # The final row is a following open price, not a strategy input.
        # The source admission below exposes earlier bars only at their own close;
        # archived candle close data for the exit execution row is not used.
        rows=market_window(tf,original[0][0],original[-1][0]+width,original[-1][0]+width)
        values=rows if include_quote else tuple(r[:-1] for r in rows)
        assert values==original, ('C11_AKE_WEAK_SOURCE_CANDLE_DIVERGENCE',tf)
        return values
    MINUTES=public_window('1m',MINUTES,MINUTE,False)
    FIVES=public_window('5m',FIVES,FIVE,True)
    raw_oi=quantity_at(tuple(t for t,_ in OI), TERMINAL)
    assert raw_oi==OI, 'C11_AKE_WEAK_SOURCE_QUANTITY_DIVERGENCE'
    OI=raw_oi
    print('C11_HOSTED_PUBLIC_AKE_WEAK_EXIT_INPUTS_BOUND_TO_NATIVE_TEST')


def apply_native_engine(path, opening, rate, bid, visible_qty, market_reads, now):
    init_db('sqlite:///'+path)
    ex = object.__new__(C11PaperExchange)
    ex._config = {'dry_run': True}
    ex._dry_run_open_orders = {}
    ex._markets = {PAIR:{'id':SYMBOL}}
    ex._api = N(fapiPublicGetKlines=opening)
    ex.get_rate = rate
    ex.exchange_has = lambda _: True
    ex.get_option = lambda _k, default=None: default
    ex.price_to_precision = lambda _p, v: round(v,6)
    ex.amount_to_precision = lambda _p, v: round(v)
    ex._amount_to_contracts = lambda _p, v: v
    ex._contracts_to_amount = lambda _p, v: v
    ex.get_fee = lambda _p, **_: .0005
    ex.get_funding_fees = lambda **_: 0.19373736851839998
    ex.get_pair_base_currency = lambda _: 'AKE'
    ex.get_pair_quote_currency = lambda _: 'USDT'

    def l2(pair,limit):
        assert pair==PAIR and limit==20
        market_reads.append(('real_simulator_book',now[0]))
        # Valid but thin visible depth must not become a C11 veto.
        return {'symbol':pair,'timestamp':now[0]+83,'bids':[[bid,visible_qty]],'asks':[[RATE,QUANTITY]]}
    ex.fetch_l2_order_book = l2
    start = ENTRY+1000
    with patch('freqtrade.exchange.exchange.dt_now',return_value=datetime.fromtimestamp(start/1000,timezone.utc)), \
         patch('freqtrade.persistence.trade_model.dt_ts',return_value=start):
        entry_raw = ex.create_order(pair=PAIR,ordertype='market',side='buy',
                                    amount=QUANTITY,rate=RATE,leverage=5)
        entry = Order.parse_from_ccxt_object(entry_raw,PAIR,'buy',QUANTITY,RATE)
    market_reads.clear()
    assert entry.safe_filled==QUANTITY and entry.average==RATE
    trade = Trade(exchange='binance',pair=PAIR,amount=QUANTITY,stake_amount=151.145806,
                  base_currency='AKE',stake_currency='USDT',is_open=True,is_short=False,
                  open_rate=RATE,open_date=datetime.fromtimestamp(start/1000,timezone.utc),
                  fee_open=.0005,fee_close=.0005,leverage=5.,contract_size=1.,
                  stop_loss=HARD,initial_stop_loss=HARD,enter_tag='c11_supplement',
                  trading_mode=TradingMode.FUTURES)
    trade.orders.append(entry)
    Trade.session.add(trade)
    Trade.commit()
    bot = FreqtradeBot.__new__(FreqtradeBot)
    bot.config = {'dry_run':True,'stake_currency':'USDT'}
    bot.exchange = ex
    bot.trading_mode = TradingMode.FUTURES
    bot.margin_mode = MarginMode.ISOLATED
    bot.strategy = N(order_types={'exit':'market','stoploss_on_exchange':False},
                     order_time_in_force={'exit':'GTC'}, confirm_trade_exit=lambda **_:True,
                     order_filled=lambda **_:None,use_custom_stoploss=False)
    bot.wallets = N(update=lambda:None)
    bot._exit_reason_cache = {}
    bot._notify_exit = lambda *_a,**_k:None
    bot.handle_protections = lambda *_:None
    return bot, trade, entry_raw['id']


def exercise(*, mode, native=None, continued=None, historical_open_book=False):
    bars = CausalBars(':memory:')
    observer = ObserverStore(':memory:')
    journal = continued[0].entry_journal if continued else CampaignJournal(':memory:')
    now = [TERMINAL + 2_000]
    market_reads = []
    called = []
    terminal_open = MINUTES[-1][1]
    assert terminal_open == .011242
    assert not historical_open_book or continued
    def opening(args):
        market_reads.append(('opening', args))
        return [[TERMINAL, str(terminal_open), 0, 0, 0, 0, TERMINAL+MINUTE-1, 0, 1]]

    def rate(*args, **kwargs):
        market_reads.append(('rate', args, kwargs))
        return terminal_open if historical_open_book else terminal_open - .000001

    if continued:
        from runtime_facts import NativeEvidence
        bot, trade = continued
        # Use the fixture's declared Binance tick precision before comparison
        # with the persisted native price; this is exact, not a tolerance.
        bid = terminal_open if historical_open_book else round(terminal_open - .000001, 6)
        assert bid == (.011242 if historical_open_book else .011241)
        assert journal is bot.slots
        (buy,) = trade.orders
        ref = buy.order_id
        assert (trade.amount, trade.open_rate, trade.initial_stop_loss) == (QUANTITY,RATE,HARD)
        Trade.session.remove()
        # Read the buy back from the same SQLite Trade session before exit.
        (trade,) = Trade.get_open_trades()
        assert [order.order_id for order in trade.orders] == [ref] and journal.owns(trade)
        facts = NativeEvidence(bot.policy, None)
        assert facts.campaign_entry(trade) == (ENTRY,QUANTITY)
        assert journal.supplement_episode(trade) == 1793472900000
        bot.exchange._api.fapiPublicGetKlines = opening
        bot.exchange.get_rate = rate
        # Explicit simulated fill inputs only; the position itself is never seeded.
        bot.exchange.get_funding_fees = lambda **_: 0.19373736851839998
        def l2(pair,limit):
            assert pair == PAIR and limit == 20
            market_reads.append(('real_simulator_book',now[0]))
            return {'symbol':pair,'timestamp':now[0], 'bids':[[bid,QUANTITY*2]],
                    'asks':[[RATE,QUANTITY]]}
        bot.exchange.fetch_l2_order_book = l2
        bot._exit_reason_cache = {}
        bot._notify_exit = lambda *_a,**_k:None
        # Omit only global notification/protection manager side effects.
        # Native fill, position close, journal and wallet are not stubbed.
        bot.handle_protections = lambda *_:None
    elif native:
        path,bid,visible_qty = native
        bot,trade,ref = apply_native_engine(path,opening,rate,bid,visible_qty,market_reads,now)
    else:
        ref = 'dry_run_buy_ake_approved_fixture'
        trade = N(id=42, pair=PAIR, amount=QUANTITY, open_rate=RATE, is_open=True,
                  is_short=False, leverage=5, enter_tag='c11_supplement', has_open_orders=False,
                  initial_stop_loss=HARD, stop_loss=HARD, exit_reason=None,
                  orders=[N(order_id=ref, ft_order_side='buy', ft_pair=PAIR,
                            status='closed', ft_is_open=False, safe_filled=QUANTITY)])
        bot = N(exchange=N(markets={PAIR:{'id':SYMBOL}},
                          _api=N(fapiPublicGetKlines=opening),get_rate=rate))

    if not continued:
        journal.ready = True
        journal.slots.pending = (SYMBOL, ENTRY, 0, None)
        journal.pending_sweep = N(episode_start=1793472900000)
        assert journal.reserve('entry', PAIR, ENTRY, QUANTITY)
        journal.acknowledge('entry', PAIR, ENTRY, ref)
        assert journal.owns(trade) and journal.supplement_episode(trade) == 1793472900000
        bot.policy = N(bars=bars,facts=N(campaign_entry=lambda _:(ENTRY, QUANTITY)))
        bot.entry_journal = journal
        bot.native_paper_exchange = lambda:True
        bot.campaign = lambda t:f'{t.id}:{t.pair}'
    else:
        bot.policy.bars = bars
        bot.policy.facts = facts
    bot.hard_guard = N(trim_can_resume=lambda _:True)
    try:
        bars.record(SYMBOL, MINUTE, tuple(
            ClosedBar(t, t+MINUTE+(1200 if t+MINUTE==TERMINAL else 0),o,h,l,c,v,0.)
            for t,o,h,l,c,v in MINUTES[:-1]))
        bars.record(SYMBOL, FIVE, tuple(
            ClosedBar(t,t+FIVE,o,h,l,c,v,q) for t,o,h,l,c,v,q in FIVES[:-1]))
        for stamp,value in OI:
            if mode=='missing_oi' and stamp==TERMINAL-FIVE:
                continue
            observer.quantity(SYMBOL,stamp,stamp,stamp,dict(symbol=SYMBOL,timestamp=stamp,sumOpenInterest=value))
        evidence = RuntimeRouteEvidence(N(weak=observer.weak_quantity_pair))
        expected = ('KNOWN_FALSE_OI','KNOWN_FALSE_OI','KNOWN_FALSE_OI','KNOWN_FALSE_HIGH',
                    'UNKNOWN_REQUIRED_QUANTITY' if mode=='missing_oi' else 'KNOWN_TRUE_QUOTE')
        if mode == 'early':
            now[0] = TERMINAL+1199
            expected = (*expected[:-1],None)
        clocks = range(ENTRY+60*MINUTE,TERMINAL+1,30*MINUTE)
        actual = tuple(evidence.weak_status(bot,PAIR,RATE,ENTRY,end,as_of=min(now[0],end+2000))
                       for end in clocks)
        assert actual==expected, ('C11_AKE_ARCHIVED_WEAK_VERDICTS', 'expected',expected,'actual',actual)

        # Keep this acceptance phase bounded to the verified first-proof trace;
        # the full minute-by-minute protection/ATR state replay is a separate test.
        peak = max((RATE, *(row[4] for row in MINUTES[:-1])))
        held = Holding.start(ENTRY,RATE,HARD)
        run_count = 0
        for status in actual:
            run_count = run_count+1 if status=='KNOWN_TRUE_QUOTE' else 0
        pending = should_exit(RATE,peak,False,run_count,run_count>=2,False)
        held = replace(held,old=replace(held.old,last_E=TERMINAL),peak_close=peak,
                       weak_run=run_count,weak_pending=pending)
        basis = CausalExitBasis(trade.id,PAIR,ENTRY,TERMINAL,held,MINUTES[-2][4],())
        routes = ArchivedRoutes(N(exit=lambda *_:basis))

        def native_paper_boundary(_bot,rec,price,check):
            called.append((price,check.exit_type,check.exit_reason,rec.amount))
            stamp=datetime.fromtimestamp(now[0]/1000,timezone.utc)
            rec.exit_reason=check.exit_reason
            rec.orders.append(N(order_id='dry_run_sell_ake_approved_fixture',ft_order_side='sell',
                                ft_pair=PAIR,status='closed',ft_is_open=False,safe_amount=QUANTITY,
                                safe_filled=QUANTITY,average=price-.000001,
                                order_date_utc=stamp,order_filled_utc=stamp))
            return True

        with ExitStack() as stack:
            stack.enter_context(patch('time.time_ns',side_effect=lambda:now[0]*1_000_000))
            if native or continued:
                clock = datetime.fromtimestamp(now[0]/1000,timezone.utc)
                stack.enter_context(patch('freqtrade.exchange.exchange.dt_now',return_value=clock))
                stack.enter_context(patch('freqtrade.persistence.trade_model.dt_ts',return_value=now[0]))
                if continued:
                    ft_clock=stack.enter_context(patch('freqtrade.freqtradebot.datetime',wraps=datetime))
                    ft_clock.now.return_value=clock
            else:
                stack.enter_context(patch.object(FreqtradeBot,'execute_trade_exit',side_effect=native_paper_boundary))
            sent = routes.after_native_protection(bot,trade)
            duplicate = routes.after_native_protection(bot,trade)
        want = mode=='complete'
        assert (sent,duplicate)==(want,False), ('C11_AKE_EXIT_DISPATCH',mode,(sent,duplicate))
        if native or continued:
            trade_id = trade.id
            Trade.session.remove()
            reread = Trade.session.get(Trade,trade_id)
            sells = [o for o in reread.orders if o.ft_order_side=='sell']
            assert len(sells)==1, ('C11_AKE_NATIVE_PERSISTED_SELL_COUNT',sells)
            sell, = sells
            actual = (reread.is_open, reread.exit_reason, reread.close_rate, sell.order_type,
                      sell.status, sell.safe_filled, sell.average)
            expected = (False, WHY, bid, 'market', 'closed', QUANTITY, bid)
            assert actual==expected, ('C11_AKE_NATIVE_SELL_PERSISTENCE','expected',expected,'actual',actual)
            assert sell.order_id in bot.exchange._dry_run_open_orders
            assert [r[0] for r in market_reads]==['opening','rate','real_simulator_book'], market_reads
            assert journal.settled_route(reread,reread.orders)==(TERMINAL+MINUTE,WHY)
        else:
            want_call = [(terminal_open-.000001,ExitType.CUSTOM_EXIT,WHY,QUANTITY)] if want else []
            assert called == want_call, ('C11_AKE_NATIVE_EXIT_CALL','expected',want_call,'actual',called)
            assert len(market_reads)==(2 if want else 0), market_reads
            assert journal.settled_route(trade,trade.orders)==((TERMINAL+MINUTE,WHY) if want else None)
            # Existing phase verifies native BUY then SELL in the same ledger and journal.
        if continued:
            assert [o.order_id for o in reread.orders if o.ft_order_side=='buy']==[ref]
            assert Trade.get_open_trades()==[]
            print('C11_AKE_SAME_NATIVE_WALLET_BUY_THEN_WEAK_EXIT_PERSISTED',
                  (ENTRY,TERMINAL,QUANTITY,reread.open_rate,reread.close_rate,reread.exit_reason),
                  flush=True)
    finally:
        if native or continued:
            Trade.session.remove()
        if not continued:
            journal.db.close()
        observer.db.close()
        bars.db.close()


if __name__=='__main__':
    for mode in ('complete','missing_oi','early'):
        exercise(mode=mode)
    print('C11_PACKAGED_AKE_APPROVED_FIRST_PROOF_TO_NATIVE_DISPATCH_RECEIPT')
    with TemporaryDirectory() as tmp:
        # Match the frozen next-open clock/price only when simulated L2 uses
        # that exact price. Preserve the separate deliberately inferior bid.
        exercise(mode='complete',native=(tmp+'/ake-original-open.sqlite',.011242,QUANTITY*2))
        exercise(mode='complete',native=(tmp+'/ake-first.sqlite',.011241,QUANTITY*2))
        print('C11_AKE_NATIVE_EXACT_OPEN_VS_ONE_TICK_BOOK_CONTROL', TERMINAL,
              .011242, .011241, flush=True)
        exercise(mode='complete',native=(tmp+'/ake-thin.sqlite',.011210,1.))
    print('C11_PACKAGED_AKE_NATIVE_MARKET_SELL_CLOSE_PERSISTED_WITH_THIN_DEPTH_AND_SLIPPAGE')
