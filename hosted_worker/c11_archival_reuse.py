"""Verify protected historical coverage while running current handoff cases fresh."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
import re
import subprocess
import sys

from c11_doc_fast_proof import (
    API, BUILD, REPO, REQ, SHA, WORKFLOW, gh, need, parse_checkout_sha,
    review_remote_base, run,
)
from c11_hist_replay_change_audit import checkout, describe
from c11_fresh_modeled_receipt import from_job_log

PARTS=('cached-blank','pinned-remote-stale','auto-stale','prepared-return',
       'early-roster-return','mixed-blank','mixed-unusable','warm-terminal-gap')
ENTRY=('nov_sixteen_day_native_primary','nov_modeled_nw5_sweep','test_nov_modeled_route_trace',
       'october_full_primary_native','test_october_full_primary_native')
INPUTS=('hosted_worker/run-nov-sixteen-day-primary.sh',
        'hosted_worker/run-nov-sixteen-day-modeled-routes.sh','hosted_worker/run-october-primary-day-zero.sh',
        'hosted_worker/stage.py','hosted_worker/build_prepared_checkpoint.py',
        'hosted_worker/fixtures/jct-reviewed-prefix.json','hosted_worker/verify_prepared_reproduction.py')
ALLOWED=frozenset('hosted_worker/source/c11_owned_modules/'+p+'.py' for p in (
    'history_startup_receipt','one_shot','release_stage','standing_launch_wire',
    'standing_release_gate','standing_release_receipt'))
MARKERS=('C11_NOV16_INDEPENDENT_TRACE_COUNTS','C11_NOV16_MODELED_ROUTE_TRACE_VERIFIED')
OCT='C11_OCT_DAY_ZERO_INDEPENDENT_TRACE_COUNTS'
FRESH_ANCHOR='1743a8b34a8fa17eae4edce44d74833968067b01'
FRESH_RUN=47457836669


# Exactly reviewed startup-only transitions for the detached paper launcher.
# Do not grant blanket reuse to these paths. The existing transitive-closure
# verification below still rejects changes reachable by any archived entry.
DOCKER_PAPER_STARTUP_ONLY = {
    # Fresh-account-specific lock/lineage on the same native startup route.
    # Exact startup files only; all historical entrypoints must still have
    # unchanged direct and transitive implementation below.
    'hosted_worker/source/c11/paper_runtime.py': (
        '138e45afc5d40de1eb0bcafcff1fa34e2288439726cd40f38d8df21eaefc780a',
        '70d60fd0f297978ab4c94ed203082df8be63329a87797b4ecd94f449ede18143'),
    'hosted_worker/source/c11_worker/v4_entry.py': (
        'fa428218b39b94c2f561f159b0914e16c07c4edcaa138527a1d1e591fa520189',
        '219189f814809b176a51b3f3e08ceeb6a4b77e5beced621062c003922a909f13'),
    'hosted_worker/source/c11_owned_modules/guarded_owner_child.py': (
        '4cc53b7bffdb7c6bc001d99a9de8ff3ecedf0785af783f573455937cd8552b84',
        '13818d5b515b9aeef5416a3d8ab3a8b3ef06fde11eaadac0c5e275b3aad65fbe'),
    'hosted_worker/source/c11_owned_modules/owner_bound_history.py': (
        '939c22eb68aae44c5c8f6ecee62b7fd3223c12356530ea92d85537f97d3cc9b9',
        '795d799ab32cc0a2e7c79a4cb27b47128b1b620c65ac3d0f6502d727b5f657ca'),
    'hosted_worker/source/c11_owned_modules/prepared_owner_history.py': (
        '77695331ae8356d9a7a151aeba648c44814d60c90f98ce56ab5a3c8f2993bb82',
        '3c59e44dcff0a9b75eadc3b9c8bf4281db7397bbdbf7ba3b826fe09907fcc0bd'),
    'hosted_worker/source/c11_owned_modules/shared_history_child.py': (
        '205dcc25747405de5e2eabe699514eca0837af1133603e6872feaa3e07b1df1a',
        'b6452cc400187e5117b4e7bdd94f86c13583b0621616bd4cfaa2119c7fc0694e'),
    'hosted_worker/source/c11_worker/startup_status.py': (
        '479030d740186628c06629d87eb5dcf1bf2c50306be02463048cafbe52346536',
        '6e412bb5b9281f190734cdfcafddb0849bf39e82307f0b8bf785433f4492a9cf'),
}



# Exact startup-only original-publication and supervised fresh-namespace bytes.
# Archive dependency closure is still checked below for every old entrypoint.
SUPERVISOR_STARTUP_ONLY = {
    'hosted_worker/source/c11_worker/docker_publication.py': (
        frozenset(('729f41bc39a5661386158450ba677747dc97c9db00dc402d64fcfe0da2fd3368',)),
        '7bdfccfd27a0ed0a593f06c3db09dd035a9e5df9178669616dc3c13fd4d191e8'),
    'hosted_worker/source/c11_worker/docker_c11_intake.py': (
        frozenset(('71c322abdbc88b4fe579dfd1792912f271986894a7a6269ed0e95f0c771eef9c',)),
        '74e4f16d496e0e76286935fcf3163f32fa9bb22e2beb9eede6319b7512e67586'),
    'hosted_worker/source/c11_worker/v4_entry.py': (
        frozenset(('219189f814809b176a51b3f3e08ceeb6a4b77e5beced621062c003922a909f13', 'fa428218b39b94c2f561f159b0914e16c07c4edcaa138527a1d1e591fa520189')),
        '448a1bdeb85a65796ef750dcf944357008ea48b4b9aea336d59a7e61b92e31a6'),
}

# Exact reviewed paper-worker changes for first-late qualification. The
# archived backtest entrypoints cannot reach these modules (checked below).
# Do not reuse the receipts for an unreviewed edit or a newly reachable path.
PAPER_LATE_ONLY = {
    'hosted_worker/source/c11_owned_modules/admission_minute_job.py': (
        'd22e412dfef7aeb4977b3dc17e3c7d1a27bdb698cfd4249f2b2fd9d0660f4591',
        '1a8f31a29811f67e3b303d266eeb64f5b43d9f9d76ae26fe8a767f5b7cea3af0'),
    'hosted_worker/source/c11_owned_modules/native_minute_admission_loop.py': (
        '729087827620b7c543f415b1bf4122263988b9474a4263175bd3c57e70e45e2c',
        '84c4c1b5acbb7043794477c6ab8e0cb7eb6f8dcaa9f7485f219dea2e7c239fa1'),
    'hosted_worker/source/c11_owned_modules/owner_wrapper.py': (
        'bd7ce5c628d35351f018bf6d1446da2067bb0a8bf99b8250d3fda93302e4a9c7',
        '608629b6a6bcd3a816b8c309e599001725909672680a8e117d463d1475196e01'),
    'hosted_worker/source/c11_owned_modules/unified_owner.py': (
        'b668c4b33893f064b7cdbd25e520e9e6b30951db1e434b8082a8d9082c420cad',
        '4892cfbfcea59a580490a432c235855a076cf490687a1a7a2b30133572af9ffb'),
    'hosted_worker/source/c11_owned_modules/warm_release_binding.py': (
        '51e11dc96036766fc731c01a053c6f892eb20598e83390549732568b0a632191',
        '15fc73967a043cc58ccb66005264744973c8cde64c5067769a8a89b675b78352'),
}


# Separately reviewed owner-only follow-up. Keep the protected predecessor
# pin: CI verifies both the candidate transition and the protected lineage.
PAPER_HELD_QUARTER_ONLY = {
    'hosted_worker/source/c11_owned_modules/native_minute_admission_loop.py':
        'a85698bcc9267a46ab1fb76b1c87bd1b0c7cb8a8d75d633c18b0724d4f10701e',
    'hosted_worker/source/c11_owned_modules/owner_wrapper.py':
        '8eaa55d15033362e47c97a3a1ad3a99b909ec80363563d6357503f221d72664f',
    'hosted_worker/source/c11_owned_modules/warm_release_binding.py':
        'd278f874197d9a6412ab91d8b740d4d21fd73f39afd97fbccbd84fe8061d3dc2',
}


# Entry sourcing only; preserve the immutable historical source-closure check.
PAPER_ARCHIVE_SIZING_ONLY = {
    'hosted_worker/source/c11_worker/standalone_policy.py': ('dd33b7921d7290775216c4e8b6b33b92a1d7bb805db7f8a71e651b4a19b72ffc', 'f2c909e196b3820437ef66106575ca1d095b56d0adeb536c5f6c9fe35de09626'),
}


# Exact live-paper late sizing evidence; archive reachability is still checked.
PAPER_LATE_PRIOR_HOUR_ONLY = {
    'hosted_worker/source/c11_worker/standalone_policy.py': (
        frozenset(('dd33b7921d7290775216c4e8b6b33b92a1d7bb805db7f8a71e651b4a19b72ffc',
                   '3705c205282415dbca9f3c320313cc68fcbc018e3f79f3b91b0b08152f62725f')),
        'a377d037cfec3d90c071215657c1a1b26dae3d79b9ad6e784d194deb9df04bf7'),
}


# Paper-only late incumbent evidence. All historical entry closures still
# have to match exactly, and any additional byte on either side fails closed.
PAPER_LATE_INCUMBENT_ONLY = {
    'hosted_worker/source/c11_worker/native_worker.py': ('9a4e6c554d5a4e6adaa31cccff222135a8443a43bd1a208fd484d6369375172b',
        'b43ba668b265ae9493f9ea706ab5aa6d51e5473e1d8a3c279c1b31d5a40170b2'),
    'hosted_worker/source/c11_worker/runtime_facts.py': ('3a2fbcb338222ce8269afdb6fd1ccbdedfaa9585c0004af69819cb2946f71068',
        'b328e6240ac5f8b3ad8b4cdb184713a0f91c0b95591e26f436a278015352f061'),
}


def late_incumbent_transition(path,before,after):
    return PAPER_LATE_INCUMBENT_ONLY.get(path)==(sha256(before).hexdigest(),sha256(after).hexdigest())


# Exact paper-only optional persistence scheduling follow-up. Archived entry
# closure and required candidate image checks are still independent gates.
PAPER_OPTIONAL_SNAPSHOT_ONLY = {
    'hosted_worker/source/c11_worker/native_worker.py': (frozenset(('9a4e6c554d5a4e6adaa31cccff222135a8443a43bd1a208fd484d6369375172b', 'b43ba668b265ae9493f9ea706ab5aa6d51e5473e1d8a3c279c1b31d5a40170b2')),
        'b17d58a8e2adc3d9e6b626aa613933986154347e8f2441f979f0b7574afd3979'),
    'hosted_worker/source/c11_worker/runtime_facts.py': (frozenset(('3a2fbcb338222ce8269afdb6fd1ccbdedfaa9585c0004af69819cb2946f71068', 'b328e6240ac5f8b3ad8b4cdb184713a0f91c0b95591e26f436a278015352f061')),
        'f8f6733890e28d02ae78a988c292034673a10ec40782e7c785e0f9657f7aa41d'),
}


# Reviewed simulated holding continuity only; archived dependency closure stays pinned.
PAPER_HOLDING_REPLAY_ONLY = {'hosted_worker/source/c11_worker/native_worker.py': (('9a4e6c554d5a4e6adaa31cccff222135a8443a43bd1a208fd484d6369375172b', 'b17d58a8e2adc3d9e6b626aa613933986154347e8f2441f979f0b7574afd3979'), '5ebdb3eabd7e8cceb1a5e79ef1865492b84f85b44d368eeb63aa9578a1adff9f'), 'hosted_worker/source/c11_worker/runtime_facts.py': (('3a2fbcb338222ce8269afdb6fd1ccbdedfaa9585c0004af69819cb2946f71068', 'f8f6733890e28d02ae78a988c292034673a10ec40782e7c785e0f9657f7aa41d'), '21d42e35d10ca04f4c93676fb8ed41fe0e05909b11313242627c661e9b4b7c49')}
PAPER_HOLDING_REPLAY_NEW = {
    'hosted_worker/source/c11_worker/paper_held_current_risk_resume.py': frozenset(('79fe77b1ee7e072e14c5fa4ff766b0cc9c6ff0b3527b9c3096b7f65bac79102e',)),
    'hosted_worker/source/c11_worker/paper_holding_continuity.py': frozenset((
        '5e4bec7ff29ce02dd004a5ec964e63f8279c21276164872be1d58371ab185b2c',
        '226498247932df10a16d0d94b350b0dfca77d156b289781953f20c79f72a1dac',
        'f4cef9c3cfd84d7774fa566b277106735359e0b0e0e16e9aab4bf5bad75b8471',
        '23d9df189fc55a57de696d64fb3ed7dc8747bbd7ade3c7b17a395685924887fd',
        # Exact current-only detached paper resumption.
        'f25635e7dfaa8b71fd464a22ad9675e56bc15c7a04e289508fd95d5861682d93',
        # Closed-hour recovery changes only the live paper continuity reader.
        '07757614624cff7bcb24f17f0cc31587dda2b695dfb0fc543b9d987e880e92f2',
    )),
}


# Exact new-only preflight helpers. They must be absent from the historical
# base, byte-pinned on the candidate and outside the archived transitive graph.
PAPER_FRESH_EPOCH_NEW = {
    'hosted_worker/source/c11_worker/fresh_epoch_admission.py':
        '974ef4dc0cfc4bc25e5c32cb5b042093bc6d3556d4cb38b0d0427a46a7d9b286',
    'hosted_worker/source/c11_worker/fresh_epoch_readonly.py':
        frozenset(('c5e55aac5cc119d296408e9c5135a658cc755415ea56435eb98063aab73fd2f8', '7b33fa87d2956c550da66f342638611855326502b5879ee0bb7cd661b2b291c9',
                    # First-refused supervisor only. The historical closure proof still runs.
                    'bcc5a1bf26a5a656003afc618eb737d84f8fc98d9b537e80e6a6ed7626edb7ea',
                    '09f68ac43846f98b8650fc2623d304204c7fb4722c0533bb46397260eb2c1035',
                    '2c9f5ce0b3b97a8643b759e5d7bd08aaed8eb37ba678615bf1d33c548f5fe4a9')),
    'hosted_worker/source/c11_owned_modules/supervisor_epoch.py':
        frozenset(('8b189e33c39c5fdc10c8709893532b0e908e9e06f71d323f66b439111aa00ee6',
                   '8be008a99088ca1f53e493d9cbeacba530915ff82b0b16a560a42f0d012a92d5',
                   '41f73131d260e9c5ef3a344f1997c7c199f8bd6d7d2e2761dfa27e217688ca17')),
    'hosted_worker/source/c11_owned_modules/fresh_epoch_receipt.py':
        'be8b9550843f34add43d1fc6b0ebad50b053dce20f7582487cc368fd45aee269',
}


def paper_holding_module_verified(path, content):
    # The archived base did not have this module. These exact bytes still
    # have to be unreachable from every archived entry point below.
    return sha256(content).hexdigest() in PAPER_HOLDING_REPLAY_NEW.get(path,())

def optional_snapshot_transition(path,before,after):
    pin=PAPER_OPTIONAL_SNAPSHOT_ONLY.get(path)
    return (pin is not None and sha256(before).hexdigest() in pin[0]
            and sha256(after).hexdigest()==pin[1])


def late_prior_hour_transition(path,before,after):
    pinned=PAPER_LATE_PRIOR_HOUR_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# Exact late observability follow-up. Native reachability is still checked
# independently below; an altered byte invalidates historical reuse.
PAPER_LATE_DIAGNOSTICS_ONLY = {
    'hosted_worker/source/c11_owned_modules/unified_owner.py':
        ('4892cfbfcea59a580490a432c235855a076cf490687a1a7a2b30133572af9ffb', 'ac70b3918287bc2c228ed113df5791b8b1ebba8fd72e9d51a35a0957ae0f6f83'),
    'hosted_worker/source/c11_owned_modules/warm_release_binding.py':
        ('d278f874197d9a6412ab91d8b740d4d21fd73f39afd97fbccbd84fe8061d3dc2', '5b6ec4f95ab311ae778bbf7110ceb5aff2cc5a61eadade1795dd1e3ca6da0c95'),
}

# Only these exact late paper-side changes preserve both archived windows.
# This is not a path exemption: every historical entry point must still
# prove no changed direct/transitive dependencies for each verified tree.
PAPER_LATE_RENEWAL_ONLY = {
    'hosted_worker/source/c11_owned_modules/warm_release_binding.py': (
        frozenset(('51e11dc96036766fc731c01a053c6f892eb20598e83390549732568b0a632191',
                   '5b6ec4f95ab311ae778bbf7110ceb5aff2cc5a61eadade1795dd1e3ca6da0c95')),
        '6fb6a30eec81659acb3931673620bf6857dc7a77ac437bd924599f6f0b9dd9d8'),
    'hosted_worker/source/c11_worker/standalone_policy.py': (
        frozenset(('dd33b7921d7290775216c4e8b6b33b92a1d7bb805db7f8a71e651b4a19b72ffc',
                   'f2c909e196b3820437ef66106575ca1d095b56d0adeb536c5f6c9fe35de09626')),
        '3705c205282415dbca9f3c320313cc68fcbc018e3f79f3b91b0b08152f62725f'),
}

def late_renewal_transition(path,before,after):
    pinned=PAPER_LATE_RENEWAL_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# Exact current paper-owner transitions; both archives must still have unchanged reachability.
PAPER_PRECALLBACK_REBIND_ONLY = {
    'hosted_worker/source/c11_owned_modules/unified_owner.py': (frozenset(('b668c4b33893f064b7cdbd25e520e9e6b30951db1e434b8082a8d9082c420cad', 'ac70b3918287bc2c228ed113df5791b8b1ebba8fd72e9d51a35a0957ae0f6f83')),
        '2579aefd9de8d892039acfcfc4738c8c1e15ac8b962727183d868814182197ac'),
    'hosted_worker/source/c11_owned_modules/warm_release_binding.py': (frozenset(('51e11dc96036766fc731c01a053c6f892eb20598e83390549732568b0a632191', '6fb6a30eec81659acb3931673620bf6857dc7a77ac437bd924599f6f0b9dd9d8')),
        '4a0c47194d6fc37d65ca1e08be4787b512e7bc8d1faf317ba5c5a02cd224a58f'),
}

def precallback_rebind_transition(path,before,after):
    pinned=PAPER_PRECALLBACK_REBIND_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# The retained-minute projection is only called by live-paper preparation.
# Retain the archive graph verification and exact source pins for both bases.
PAPER_RETAINED_MINUTE_PREFIX_ONLY = {
    'hosted_worker/source/c11_owned_modules/warm_release_binding.py': (
        frozenset(('51e11dc96036766fc731c01a053c6f892eb20598e83390549732568b0a632191', '4a0c47194d6fc37d65ca1e08be4787b512e7bc8d1faf317ba5c5a02cd224a58f')),
        '6ba8a7e1cd72639601f785e9c46c5b66a9dd8cbda3366c98243124b6b87521a4'),
}

def retained_minute_prefix_transition(path,before,after):
    pinned=PAPER_RETAINED_MINUTE_PREFIX_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# Only the exact paper late path changed. The historical reachability
# and unchanged historic receipt checks below still fail closed.
PAPER_TERMINAL_FIVE_PROJECTION_ONLY = {
    'hosted_worker/source/c11_owned_modules/warm_release_binding.py': (
        frozenset(('51e11dc96036766fc731c01a053c6f892eb20598e83390549732568b0a632191', '6ba8a7e1cd72639601f785e9c46c5b66a9dd8cbda3366c98243124b6b87521a4')),
        '76b79b68c2c996f3a10170a66e5eb43d46884bdc758b15c22a9259507ffe421b'),
}

def terminal_five_projection_transition(path,before,after):
    pinned=PAPER_TERMINAL_FIVE_PROJECTION_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# Only the exact reviewed paper handoff changes. The historical import
# closure and protected receipts must still pass independently.
def late_exact_anchor_transition(path,before,after):
    return (path=='hosted_worker/source/c11_owned_modules/warm_release_binding.py'
            and sha256(before).hexdigest() in (
                '51e11dc96036766fc731c01a053c6f892eb20598e83390549732568b0a632191',
                '76b79b68c2c996f3a10170a66e5eb43d46884bdc758b15c22a9259507ffe421b')
            and sha256(after).hexdigest()=='d9c9c1927e90e631b154682513b4a151ffba9cb0fa11980b0e96a72096e4a045')


# Exact same-pass paper-owner retry. The protected-history importer graph is
# still checked for every archived entrypoint; these file paths alone never
# authorize reuse, and exact candidate-native proof is still mandatory.
PAPER_UNWIRED_REQUEUE_ONLY = {
    'hosted_worker/source/c11_owned_modules/compiled_candidate_factory.py': (
        frozenset(('bf44c99844643c4e1a66c193688eeb19954e12054f67185db0eab46d07489283',)),
        'f653ae9a86a1a4bb5a3c422878bdeeca85d1ed45199baf65e6d5456718d20a53'),
    'hosted_worker/source/c11_owned_modules/unified_owner.py': (
        frozenset(('b668c4b33893f064b7cdbd25e520e9e6b30951db1e434b8082a8d9082c420cad',
                   '2579aefd9de8d892039acfcfc4738c8c1e15ac8b962727183d868814182197ac')),
        '870733b7e6ac0555dd6073371d3cc6c3144f4a6d265b34eb72d90b1cfed2c108'),
}


def unwired_requeue_transition(path,before,after):
    pinned=PAPER_UNWIRED_REQUEUE_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# This exact paper telemetry change cannot access the pinned historical entrypoints.
# Its own packaged Worker proof remains compulsory and must use the new bytes.
PAPER_TERMINAL_PRE_GO_TRACE_ONLY = {
    'hosted_worker/source/c11_owned_modules/native_primary_lane.py': (
        frozenset(('5984e2fcbfbf49135b87ecf5bd589541222842dd0c5a6f298dacd879ca39e1b5',)),
        'f7342be40a7c9e99fecb0a50290ccd2087f4cdb37a4b5395334453094a67dfd3'),
    'hosted_worker/source/c11_owned_modules/parallel_history_pages.py': (
        frozenset(('0f183bca50caea16d77d3a39bc8d71837ed16da2623595df160890fbd1e81f49',)),
        '99056e27e6f61e54a83f43ee2e55117d5f56c6b7dc7d5bc0f55860e07be144c1'),
    'hosted_worker/source/c11_owned_modules/retained_page_schema.py': (
        frozenset(('de907909b04fd2bac116e1f6150cb1a5db8992d567ee2bbb14f4a2dfa7f7ea9f',)),
        '5a902db298ccb9e4fe06991d2740665f29992006fd0ca6b7505fcda3c106571f'),
    'hosted_worker/source/c11_owned_modules/shared_history_forwarder.py': (
        frozenset(('66b034b3b94a1f9983681daabf90bd35e307eebe95af00442bf99e11622fd9fa',)),
        'fa65ccfc60f16bda76e1e448ad507d7c0d91ade35c091a9442bfa08807ace244'),
}


def terminal_pre_go_transition(path,before,after):
    pinned=PAPER_TERMINAL_PRE_GO_TRACE_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# Exact original-paper request telemetry; archived entries must still prove
# unchanged transitive imports and input pins. The new image is tested fresh.
PAPER_ORIGINAL_PREWIRE_TRACE_ONLY = {
    'hosted_worker/source/c11_owned_modules/dedicated_queue.py': (frozenset(('a63961da39deb04ff0e41a10b5efc6f27f8037372510bd9a7c45bf0e0b8d657f',)),
        'f9de34034336209e1101401085b919c730d94e4141f3077ac33e32bbb7977a0f'),
    'hosted_worker/source/c11_owned_modules/diagnostic_schema.py': (frozenset(('89c6bc0baaeb622efe3643ff57f912a2944033edc09c1c8d11138f15005c938f',)),
        'fb55aa8cb0a53adcac4807a2d152af0e309ce2e507d80cd1a94ff6d5bde92779'),
    'hosted_worker/source/c11_owned_modules/first_gate.py': (frozenset(('5c68f1eb0e4ce68574de007447bd3f68799fca3b5236f794c01835925b687283',)),
        'e6b11cdcec75ae89393b25656ad55e132700ae4161d54f86d583ddf10eb30bae'),
    'hosted_worker/source/c11_owned_modules/unified_owner.py': (frozenset(('870733b7e6ac0555dd6073371d3cc6c3144f4a6d265b34eb72d90b1cfed2c108', 'b668c4b33893f064b7cdbd25e520e9e6b30951db1e434b8082a8d9082c420cad')),
        '9fdc84813623bfe3c9bf99ef3e3971528a8b08705d507eabd7aca1d309b865fa'),
}


def original_prewire_transition(path,before,after):
    pinned=PAPER_ORIGINAL_PREWIRE_TRACE_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# Exact diagnostic-only intake delta. This does not change history scope;
# archive entrypoints and input fingerprints remain independently checked.
PAPER_REVIEWED_SCOPE_RECEIPT_ONLY = {
    'hosted_worker/source/c11_owned_modules/current_history.py': (frozenset(('5df5c9a0dd5d2592214f523917f4dfa345e1c70a14ba59f205d84628f88e0b37',)),
        'b22cc256dcae7e480ac89dd1d0b45f7c067203f517f2590b07aac88ed769f299'),
    'hosted_worker/source/c11_owned_modules/prepared_owner_history.py': (frozenset(('3c59e44dcff0a9b75eadc3b9c8bf4281db7397bbdbf7ba3b826fe09907fcc0bd', '77695331ae8356d9a7a151aeba648c44814d60c90f98ce56ab5a3c8f2993bb82')),
        '5ecc94b37f039832929b05aba3130955bc039410506126b43a53de1770971254'),
    'hosted_worker/source/c11_owned_modules/retained_page_schema.py': (frozenset(('5a902db298ccb9e4fe06991d2740665f29992006fd0ca6b7505fcda3c106571f', 'de907909b04fd2bac116e1f6150cb1a5db8992d567ee2bbb14f4a2dfa7f7ea9f')),
        'ce912f07e18167295e4986708add424db2e86e5892e6aed80d16ee2be187f889'),
}


def reviewed_scope_receipt_transition(path,before,after):
    pinned=PAPER_REVIEWED_SCOPE_RECEIPT_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


# Exact current-paper recovery bytes; archived entrypoint/import closure
# and every existing frozen strategy input still have to match.
PAPER_OPG_NATIVE_RETAINED_ONLY = {
    'hosted_worker/source/c11_owned_modules/auto_cold_archive.py': (frozenset(('46d217964b9c0c2a738f063b1b83280b443f9672ccdc686d71ed931bb9ea17f6',)),
        '714be683f491331501f2ac0d900a90a4ab838fc7b4dc0dcda0299ed86ba0ecd2'),
    'hosted_worker/source/c11_owned_modules/cold_archive_binding.py': (frozenset(('682285fcf58637b31421c5238df8c43041fb6ed8f77f78c1116c1557de04f5d9',)),
        '8ca34e484dfa362131bb1458d2ae8707aa2ac169399ffecef514903b845b91ee'),
    'hosted_worker/source/c11_owned_modules/prepared_owner_history.py': (frozenset(('5ecc94b37f039832929b05aba3130955bc039410506126b43a53de1770971254', '77695331ae8356d9a7a151aeba648c44814d60c90f98ce56ab5a3c8f2993bb82')),
        '4c3c126ecc2ddb90cc22b2fa85772acb4fa199b5278ff79f4f53cdd67335d39c'),
    'hosted_worker/source/c11_owned_modules/reviewed_opg_selector.py': (frozenset(('2e48a91a15cb040caaec20a24513faa9de32fac64918e77f306c1fddfb46863e',)),
        'cb07b08f152085b518faa1c5e60ffa64f3a9be89d31c1309b8e366958f8d7ea1'),
}


def opg_native_retained_transition(path,before,after):
    pinned=PAPER_OPG_NATIVE_RETAINED_ONLY.get(path)
    return (pinned is not None and sha256(before).hexdigest() in pinned[0]
            and sha256(after).hexdigest()==pinned[1])


def late_only_transition(path,before,after):
    reviewed=PAPER_LATE_ONLY.get(path)
    transition=(sha256(before).hexdigest(),sha256(after).hexdigest())
    if reviewed==transition:
        return True
    followup=PAPER_HELD_QUARTER_ONLY.get(path)
    if reviewed is not None and followup is not None and (
            transition[0] in reviewed and transition[1]==followup):
        return True
    # Exact append-only allowance for disjoint live paper data preparation.
    # Historical entrypoint dependency closure below must still be identical.
    if (path=='hosted_worker/source/c11_owned_modules/native_minute_admission_loop.py' and reviewed is not None and
            transition[0] in (*reviewed,followup) and transition[1]=='2b0aba0d46f52ea5ac0a230174683d4e6bad428f1b4735cd3346dc838c4f5a3a'):
        return True
    diagnostics=PAPER_LATE_DIAGNOSTICS_ONLY.get(path)
    return (reviewed is not None and diagnostics is not None
            and transition[1]==diagnostics[1]
            and (transition[0] in reviewed or transition[0]==diagnostics[0]))


# Only exact fresh supervisor relay transitions, never a filename exemption.
# Independently reject changed transitive inputs to every protected replay root.
PAPER_PUBLIC_RELAY_ONLY = {
    'hosted_worker/source/c11_owned_modules/async_native_ccxt.py': (
        frozenset(('943512c2e39f6b893dd7df6e8108a56028649c5456a239e95a1205b4af213505',)),
        'be4a31710d51359a82115e16c0f676794066abf67f5fc3d0745c45c685bee880'),
    'hosted_worker/source/c11_owned_modules/compiled_candidate_factory.py': (
        frozenset(('bf44c99844643c4e1a66c193688eeb19954e12054f67185db0eab46d07489283', 'f653ae9a86a1a4bb5a3c422878bdeeca85d1ed45199baf65e6d5456718d20a53')),
        'c794f204473405e7c40685980adc08cac797abcb1c531b4cd3c545a53be83d5b'),
    'hosted_worker/source/c11_owned_modules/guarded_owner_child.py': (
        frozenset(('13818d5b515b9aeef5416a3d8ab3a8b3ef06fde11eaadac0c5e275b3aad65fbe', '4cc53b7bffdb7c6bc001d99a9de8ff3ecedf0785af783f573455937cd8552b84')),
        'bb5952d172a5e3f5351f37957c1678fe64db92bdfef5b9ff3b782719c778308e'),
    'hosted_worker/source/c11_owned_modules/installed_build_inputs.py': (
        frozenset(('2cf974db3cf1eee75620c66c1e8d38f287ac1869f28b91754316a8777bd13c3c',)),
        'd8adf33117ae4d1a547d8462e523776b7696d54e69bc7334426a866fd40925bc'),
    'hosted_worker/source/c11_owned_modules/public_history_ccxt.py': (
        frozenset(('b2672440139989a2625a5ed6ab6af33cb95dbccb6c530584b1fd4a9b788c3ecd',)),
        '110aef599cea593472dc6d4e341c964a9f205f180f392e5b8d272d9537a11a9a'),
    'hosted_worker/source/c11_owned_modules/public_oi_receipt.py': (
        frozenset(('e2f225170379cf98005a839467f0b68c508290bb161f63885aec909b41263b20',)),
        'b990667e1df213fb0a034c83a1cb7734561eb906569667ab9208b31c4fdb1508'),
    'hosted_worker/source/c11_owned_modules/shared_history_child.py': (
        frozenset(('205dcc25747405de5e2eabe699514eca0837af1133603e6872feaa3e07b1df1a', 'b6452cc400187e5117b4e7bdd94f86c13583b0621616bd4cfaa2119c7fc0694e')),
        '2f0b21b28427a020405abb4b25749126838291eee3181205052a3c5700371bfb'),
    'hosted_worker/source/c11_worker/binance_quantity.py': (
        frozenset(('19a3210b16597382c7c97fe79d12d7465335d2bbeec8521360c12848614e26eb',)),
        '4018fbf385db09abc7bba7f37c66ef05149365469f177eb4c3db6925232d03cc'),
    'hosted_worker/source/c11_worker/entry_feed.py': (
        frozenset(('92f73acf641bb9597be593d2ce9d8c1a057b0fbd6aaec67e988bd9c516ffb710',)),
        '5f62b29ce458f58d17e27d7fc16ac8fa8329504e0e3b6702bbf774081a021f7f'),
    'hosted_worker/source/c11_worker/ports/c11_paper_exchange.py': (
        frozenset(('6fd2cf4b000b1309fe36b520c95c88ea2c026414fe52fd07e8c61030ad9da858',)),
        '77c1018c90985d196de5121de7a104702e1b4cf80a024e28a80e054e7dda47c2'),
    'hosted_worker/source/c11_worker/public_market.py': (
        frozenset(('ede3ed09305fb6e376f255b93766cf122c4f03ccf2b6a378e8f1cd4c4fa74007',)),
        'dd8783a9c0fbbfe80a1dd160c958de36643b7504d3ed61ea53dc7da6c1422b28'),
}

PAPER_PUBLIC_RELAY_NEW = {
    'hosted_worker/source/c11_owned_modules/supervisor_relay.py': '8e285a4371a7e935849bfdea05b6b46716adf2fc628924031aac411e4c271317',
    'hosted_worker/source/c11_owned_modules/paper_public_relay.py': frozenset(('b18a91282968d3d8b8dd2987d586c85613da99ead8c940edd7031a708493c574', 'f71734cae6f737b15cbacc83c93c21b3ae0c71e963aef8ec5bc10ed4b4390c58')),
    'hosted_worker/source/c11_owned_modules/fresh_supervisor_seed.py': 'c7f7b2f8d01dd3d13d30f707d4c65ee09a8e6714f0361341947c4c64540d8601',
    'hosted_worker/source/c11_owned_modules/paper_relay_archive.py': '5162fddd01871ec57ef98e9310bac31d81b6a7bafd9f9442fb09e89fb7e3f520',
}


def paper_public_relay_transition(path, before, after):
    pair=PAPER_PUBLIC_RELAY_ONLY.get(path)
    return bool(pair and sha256(before).hexdigest() in pair[0] and sha256(after).hexdigest()==pair[1])


def startup_only_transition(path,before,after):
    return DOCKER_PAPER_STARTUP_ONLY.get(path)==(sha256(before).hexdigest(),sha256(after).hexdigest())


def runtime_fault_diagnostics_transition(path,before,after):
    # Narrow source identity only. verify_scope still independently checks
    # all archived entrypoints and fixture/image recipe pins below.
    if path != 'hosted_worker/source/c11_worker/startup_status.py':
        return False
    previous = {
        '479030d740186628c06629d87eb5dcf1bf2c50306be02463048cafbe52346536',
        '6e412bb5b9281f190734cdfcafddb0849bf39e82307f0b8bf785433f4492a9cf',
    }
    original = 'abdbb7a47741a9555248b0a2c8021e6fce22c348100edb93b9746ed71cd89a7c'
    exact_site_labels = 'def37a5fe6dd95bc069bdde31010dee9c7e78e634ff28cd20d01158e57ea6e62'
    a,b = sha256(before).hexdigest(),sha256(after).hexdigest()
    # PR308 expands only fixed diagnostic labels. Preserve the earlier
    # transitions and exact independently reviewed diagnostic-only successor;
    # archived graph/inputs/recipe and official receipt verification still run.
    return ((a in previous and b == original) or
            (a in previous | {original} and b == exact_site_labels))


def checked_rows(log, part):
    for name in MARKERS:
        rows=re.findall(r'(?m)^\S+ '+name+r' (\{[^\n]+\})\s*$',log)
        need(len(rows)==1 and json.loads(rows[0])['partition']==part,'ARCHIVE_PARTITION_PROOF_MISSING')


def checked_october(log):
    rows=re.findall(r'(?m)^\S+ '+OCT+r' (\{[^\n]+\}) (\d+)\s*$',log)
    need(len(rows)==1 and 0<int(rows[0][1])<=1503,'ARCHIVE_OCTOBER_PROOF_MISSING')


VOLUME_REPLAY_BASE = '0df83d85ee94c18471b37f6648a981671f3d0d17'
VOLUME_REPLAY_SCOPE = {
    'hosted_worker/source/c11_worker/native_worker.py': (
        '5ebdb3eabd7e8cceb1a5e79ef1865492b84f85b44d368eeb63aa9578a1adff9f',
        'f314ade99e8e6d00fcb5f5ce920d986bffdc51c1c92bb915f23bd30fc2fca7a7'),
    'hosted_worker/source/c11_worker/ports/c11_native_rules.py': (
        '5c7f32afd83a87c9ee94f78ae7cb59c6053030176b3c0ec1f6d49df70208d836',
        '8d40fd0efab55dbb3d871ac532667d035b97db3b9bd05496709ae18fd4093fed'),
    'hosted_worker/source/c11_worker/sizing/c11_exact_sizing.py': (
        '79035b9260b01777bd22c9369adfc322ed5886bbac172a736d9587ea0d5300c8',
        '24dfc1dd32e335eabbf078b9f335003c95230fe0c2ef0fd46e2300e6e958cc1b'),
    'hosted_worker/source/c11_worker/sizing/paper_capacity_c3oi_capped.py': (
        '25b032f4dc647b17f2fb76f9b2b2de4ee7fbf47d3815e01224e658b99368e534',
        '7c0cdc76915014f54d376d9657100da8032aa089ed790fc2d5caaf4e6df0099c'),
    'hosted_worker/source/c11_worker/sizing/paper_p3_intent_c3oi_capped.py': (
        '7495003c2f79cb4f3e61259e104c0c8c839e6dc6552bdb2a24541755b229bf7c',
        '90989a367565b46c05024832fc2d875444398863e29dc516a567022a97936fdb'),
    'hosted_worker/source/c11_worker/standalone_policy.py': (
        'a377d037cfec3d90c071215657c1a1b26dae3d79b9ad6e784d194deb9df04bf7',
        '38b3080c11b6a6811ea04eaefad43be004ee4f183d5ae4e98576833695093791'),
}
VOLUME_MODELED_DEPENDENCIES = frozenset(
    path for path in VOLUME_REPLAY_SCOPE if "/sizing/" in path or path.endswith("/c11_native_rules.py")
)

# Native predecessor operations are not an archived route. Pin this entire
# leaf delta, then still verify every archive input and transitive closure.
OPERATIONAL_PREDECESSOR_BASE = 'd6ad6ca653ea25acb6cb3275e655f247ce0a6b05'
OPERATIONAL_PREDECESSOR_SCOPE = {
    'hosted_worker/source/c11/paper_runtime.py': (
        '70d60fd0f297978ab4c94ed203082df8be63329a87797b4ecd94f449ede18143',
        'fdcd89010fca15279784b56da22d81378ef6649252b90ecff40825b6d9664668'),
    'hosted_worker/source/c11_owned_modules/one_shot.py': (
        'dc43317a4b48470020797d819176ec740f0db3b41b673581653899e6683a4f73',
        '293e4df536577e6249b5442c436f0e3f13a2dc3a36fe3546aab63ccfe703f7b6'),
    'hosted_worker/source/c11_owned_modules/operational_predecessor.py': (
        None,
        '4249768c68ddeae7e59d4e4158b650456a4cd774de0f4b88668822a5e058519f'),
    'hosted_worker/source/c11_owned_modules/operational_selected_grant.py': (
        None,
        '305d996b73adcc34b3f3b225ed0b16e8795d437ddfacfae4d694b0ddeb548287'),
    'hosted_worker/source/c11_owned_modules/operational_writer_reservation.py': (
        None,
        '5aad8c7eb4226147ea57fd60689305e60ff02c5b01c102e35b6dc831b0311e69'),
    'hosted_worker/source/c11_owned_modules/operational_writer_transfer.py': (
        None,
        '485fb56c0dc25e16b45cfae898c283f7299d82c22b4fd7058ff56b7357d4758e'),
    'hosted_worker/source/c11_owned_modules/operational_writer_transport_receipt.py': (
        None,
        'cf090e457004a1652cb9b522b6cfdd92dbbf76fddf82e72e646e0fa5ba66f7f7'),
    'hosted_worker/source/c11_owned_modules/release_stage.py': (
        'b7bde49fda51553fa22edcb25cd7cceef6ebc3476c4478fd9d8f040bbc58fbac',
        '2cc8227ba325f1c5eec94d6cb5161a2857b5a2f47fca5a52edd27199abd3d236'),
    'hosted_worker/source/c11_worker/v4_entry.py': (
        '448a1bdeb85a65796ef750dcf944357008ea48b4b9aea336d59a7e61b92e31a6',
        '8e38c299a4e334c5901977c5fe8ab8c94c2f7ae44169f2945e7b6877c9482290'),
}


# Only the reviewed ordinary first-capture startup code. All dated runner
# inputs remain exact and the complete historical import-closure check still
# runs. Neither a touched fixture nor reachable historical code is waived.
ORDINARY_INITIAL_CAPTURE_SCOPE = {
    'hosted_worker/source/c11_worker/docker_c11_intake.py': (
        '74e4f16d496e0e76286935fcf3163f32fa9bb22e2beb9eede6319b7512e67586',
        '271de03b0f031957a5b6e355aeeefd23bf16a64566777f605caf104ba85bafd8'),
    'hosted_worker/source/c11_worker/docker_observer.py': (
        '6a207f43b5bb40a1d0df51a26b98da1d4a26ee9e51f6462fc0fabfa936b418d4',
        'c2959cd7b29b53de837eef794aee72dc7c9712e8f073d810615a7f8a58f2b641'),
    'hosted_worker/source/c11_worker/v4_entry.py': (
        '8e38c299a4e334c5901977c5fe8ab8c94c2f7ae44169f2945e7b6877c9482290',
        '672d4c689373271e91c3cca100a5cb837baf596bfe04f3c8a55fe10a985f3097'),
}


def ordinary_initial_capture_transition(base, exact, changed, show):
    relevant=set(changed)&ORDINARY_INITIAL_CAPTURE_SCOPE.keys()
    return relevant==ORDINARY_INITIAL_CAPTURE_SCOPE.keys() and all(
        (sha256(show(base,path)).hexdigest(),sha256(show(exact,path)).hexdigest())==pair
        for path,pair in ORDINARY_INITIAL_CAPTURE_SCOPE.items())


def operational_predecessor_transition(base, exact, changed, show):
    if base != OPERATIONAL_PREDECESSOR_BASE or set(changed) != set(OPERATIONAL_PREDECESSOR_SCOPE):
        return False
    for path, (before, after) in OPERATIONAL_PREDECESSOR_SCOPE.items():
        if before is None:
            if run('git', 'ls-tree', base, '--', path):
                return False
        elif sha256(show(base, path)).hexdigest() != before:
            return False
        if sha256(show(exact, path)).hexdigest() != after:
            return False
    return True


# Exactly this incident validation-only module is a new source leaf.
# It may not be referenced by any runtime or deployment code. Historical
# input, recipe and transitive closure checks remain mandatory below.
INCIDENT_VALIDATION_PATH='hosted_worker/source/c11_worker/paper_incident_validation.py'
INCIDENT_VALIDATION_SHA='fd0fc5ca8145d8141e286b6a4dbc1c2ee2c486256cd8e6d457cbee8f99df16b3'
INCIDENT_VALIDATION_REFERENCES=frozenset((
    'hosted_worker/test_paper_held_current_risk_resume.py',
    'release_regressions/test_paper_incident_validation.py',
    '.github/workflows/c11-ci.yml',
    'hosted_worker/c11_archival_reuse.py',
    'hosted_worker/test_c11_archival_reuse.py',
))

def incident_validation_new_leaf(base, exact, path, show):
    if path!=INCIDENT_VALIDATION_PATH or run('git','ls-tree',base,'--',path):
        return False
    if sha256(show(exact,path)).hexdigest()!=INCIDENT_VALIDATION_SHA:
        return False
    # Read exact committed tree only, not a mutable checkout. Refuse any
    # newly introduced reference except the exact proof/CI paths above.
    grep=subprocess.run(['git','grep','-l','-F','paper_incident_validation',exact,'--'],
                        capture_output=True,check=False,timeout=15)
    if grep.returncode not in (0,1):
        return False
    refs=set()
    for line in grep.stdout.decode().splitlines():
        if not line.startswith(exact+':'):return False
        refs.add(line[len(exact)+1:])
    return refs<=INCIDENT_VALIDATION_REFERENCES and {
        'hosted_worker/test_paper_held_current_risk_resume.py',
        'release_regressions/test_paper_incident_validation.py',
        '.github/workflows/c11-ci.yml',
    }<=refs


# Exact held startup-only stopped-outage proposal. No general new module
# allowance: all five source blobs, their old origin and all historical
# dependency closures must match. In particular, the original incident leaf
# exception still forbids runtime references on every other transition.
STOPPED_OUTAGE_STARTUP_SCOPE={
    'hosted_worker/source/c11_owned_modules/operational_outage_supplement.py':(None,'e807a4d31a76e3ada05d1dc3360936cdfb7f3a5bd40d44e0ae86a27939c4c16e'),
    'hosted_worker/source/c11_owned_modules/stopped_outage_attestation.py':(None,'17449d6ea6895a0985f1b8d8050c81187e7d7b674399dcb3d97653c513c526fd'),
    'hosted_worker/source/c11_owned_modules/stopped_outage_entry_preflight.py':(None,'3ea7cacebfe4b12c9fdb6b34a18c09621e5f5f30d86b3590faa9dd5a8e4e220b'),
    INCIDENT_VALIDATION_PATH:(INCIDENT_VALIDATION_SHA,'75df029ace4f6384d254298fc8aa2a733fbdf2660fdc658567661f33d8be1dff'),
    'hosted_worker/source/c11_worker/v4_entry.py':('672d4c689373271e91c3cca100a5cb837baf596bfe04f3c8a55fe10a985f3097','d3dd90eaebda2345a8eb13a40801827777e6e3643aacf935c0e6a9889dbdec8e'),
}
STOPPED_OUTAGE_REVIEW_BASES=frozenset(('3d09a5a5158602686db5d210e42278aa0211f613','2032cad335555dc955279ac8c7a43f3cfe6e78ec'))

def stopped_outage_startup_transition(base,exact,changed,show):
    if base not in STOPPED_OUTAGE_REVIEW_BASES or not set(STOPPED_OUTAGE_STARTUP_SCOPE)<=set(changed):
        return False
    for path,(before,after) in STOPPED_OUTAGE_STARTUP_SCOPE.items():
        present=bool(run('git','ls-tree',base,'--',path))
        if path==INCIDENT_VALIDATION_PATH and base=='2032cad335555dc955279ac8c7a43f3cfe6e78ec':
            before=None
        if present!=(before is not None) or (present and sha256(show(base,path)).hexdigest()!=before):
            return False
        if not run('git','ls-tree',exact,'--',path) or sha256(show(exact,path)).hexdigest()!=after:
            return False
    return True


def archive_replay_mode(base, exact):
    try:
        verify_scope(base, exact)
        return 'reuse'
    except ValueError as error:
        if str(error) not in ('C11_DOC_FAST_ARCHIVE_RUNTIME_SCOPE_CHANGED',
                              'C11_DOC_FAST_ARCHIVE_REACHABLE_MODULE_CHANGED'):
            raise
    verify_scope(base, exact, fresh_modeled=True)
    return 'fresh-modeled'


def verify_scope(base,exact,*,fresh_modeled=False):
    def show(sha,name):
        return run('git','show',f'{sha}:{name}')
    for name in INPUTS:
        need(show(base,name)==show(exact,name),'ARCHIVE_TEST_OR_INPUT_CHANGED')
    backup=show(base,'hosted_worker/fetch_release_fixture.py')
    current=show(exact,'hosted_worker/fetch_release_fixture.py')
    extra=b"                                            'c11-full-official-history-v1.tar.gz',\n"
    need(backup==current or (current.count(extra)==1 and backup==current.replace(extra,b'')),
         'ARCHIVE_FETCH_VALIDATION_CHANGED')
    name='hosted_worker/run-github-replay.sh'
    def recipe(value):
        chunk=value.split(b'    mkdir -p "$artifact"\n')[1].split(b'else\n    # The envelope')[0]
        pins=tuple(line for line in value.splitlines() if line.startswith((b'base=',b'fixture_sha=',b'warm_sha=')))
        return pins,chunk
    need(recipe(show(base,name))==recipe(show(exact,name)),'ARCHIVE_IMAGE_RECIPE_CHANGED')
    changed=run('git','diff','--name-only','-z',base,exact,'--','hosted_worker/source',
                'native_ccxt_projection','native_history_scheduler').decode().split('\x00')[:-1]
    if fresh_modeled:
        need(base==VOLUME_REPLAY_BASE and set(changed)==set(VOLUME_REPLAY_SCOPE)
             and all(VOLUME_REPLAY_SCOPE[path]==(sha256(show(base,path)).hexdigest(),
                                                 sha256(show(exact,path)).hexdigest())
                     for path in changed), 'ARCHIVE_FRESH_MODELED_SCOPE_MISMATCH')
    startup_exact = not fresh_modeled and operational_predecessor_transition(base,exact,changed,show)
    ordinary_startup = not fresh_modeled and ordinary_initial_capture_transition(base,exact,changed,show)
    outage_startup = not fresh_modeled and stopped_outage_startup_transition(base,exact,changed,show)
    for path in sorted(set(changed)-ALLOWED):
        if fresh_modeled or startup_exact or (ordinary_startup and path in ORDINARY_INITIAL_CAPTURE_SCOPE) or (outage_startup and path in STOPPED_OUTAGE_STARTUP_SCOPE):
            continue
        if path=='hosted_worker/source/c11_worker/fresh_epoch_readonly.py' and run('git','ls-tree',base,'--',path):
            # Current protected main already contains the signed fresh
            # reader. Only this exact extraction of common read-only
            # checks is compatible; the archival closure check still runs.
            need((sha256(show(base,path)).hexdigest(),sha256(show(exact,path)).hexdigest())
                 in {
                     ('c5e55aac5cc119d296408e9c5135a658cc755415ea56435eb98063aab73fd2f8',
                      '7b33fa87d2956c550da66f342638611855326502b5879ee0bb7cd661b2b291c9'),
                     ('7b33fa87d2956c550da66f342638611855326502b5879ee0bb7cd661b2b291c9',
                      'bcc5a1bf26a5a656003afc618eb737d84f8fc98d9b537e80e6a6ed7626edb7ea'),
                     ('c5e55aac5cc119d296408e9c5135a658cc755415ea56435eb98063aab73fd2f8',
                      'bcc5a1bf26a5a656003afc618eb737d84f8fc98d9b537e80e6a6ed7626edb7ea'),
                     ('c5e55aac5cc119d296408e9c5135a658cc755415ea56435eb98063aab73fd2f8',
                      '09f68ac43846f98b8650fc2623d304204c7fb4722c0533bb46397260eb2c1035'),
                     ('7b33fa87d2956c550da66f342638611855326502b5879ee0bb7cd661b2b291c9',
                      '09f68ac43846f98b8650fc2623d304204c7fb4722c0533bb46397260eb2c1035'),
                     ('bcc5a1bf26a5a656003afc618eb737d84f8fc98d9b537e80e6a6ed7626edb7ea',
                      '09f68ac43846f98b8650fc2623d304204c7fb4722c0533bb46397260eb2c1035'),
                     ('c5e55aac5cc119d296408e9c5135a658cc755415ea56435eb98063aab73fd2f8',
                      '2c9f5ce0b3b97a8643b759e5d7bd08aaed8eb37ba678615bf1d33c548f5fe4a9'),
                     ('7b33fa87d2956c550da66f342638611855326502b5879ee0bb7cd661b2b291c9',
                      '2c9f5ce0b3b97a8643b759e5d7bd08aaed8eb37ba678615bf1d33c548f5fe4a9'),
                     ('bcc5a1bf26a5a656003afc618eb737d84f8fc98d9b537e80e6a6ed7626edb7ea',
                      '2c9f5ce0b3b97a8643b759e5d7bd08aaed8eb37ba678615bf1d33c548f5fe4a9'),
                     ('09f68ac43846f98b8650fc2623d304204c7fb4722c0533bb46397260eb2c1035',
                      '2c9f5ce0b3b97a8643b759e5d7bd08aaed8eb37ba678615bf1d33c548f5fe4a9'),
                 }, 'ARCHIVE_RUNTIME_SCOPE_CHANGED')
            continue
        if path=='hosted_worker/source/c11_owned_modules/supervisor_epoch.py' and run('git','ls-tree',base,'--',path):
            # Exact source transitions only; the import closure still rejects
            # changes reachable by archived market replay.
            need((sha256(show(base,path)).hexdigest(),sha256(show(exact,path)).hexdigest()) in {
                 ('8b189e33c39c5fdc10c8709893532b0e908e9e06f71d323f66b439111aa00ee6',
                  '8be008a99088ca1f53e493d9cbeacba530915ff82b0b16a560a42f0d012a92d5'),
                 ('8b189e33c39c5fdc10c8709893532b0e908e9e06f71d323f66b439111aa00ee6',
                  '41f73131d260e9c5ef3a344f1997c7c199f8bd6d7d2e2761dfa27e217688ca17'),
                 ('8be008a99088ca1f53e493d9cbeacba530915ff82b0b16a560a42f0d012a92d5',
                  '41f73131d260e9c5ef3a344f1997c7c199f8bd6d7d2e2761dfa27e217688ca17'),
                 }, 'ARCHIVE_RUNTIME_SCOPE_CHANGED')
            continue
        if path==INCIDENT_VALIDATION_PATH:
            need(incident_validation_new_leaf(base,exact,path,show),'ARCHIVE_RUNTIME_SCOPE_CHANGED')
            continue
        if path in PAPER_FRESH_EPOCH_NEW:
            need(not run('git','ls-tree',base,'--',path)
                 and (sha256(show(exact,path)).hexdigest() in PAPER_FRESH_EPOCH_NEW[path]
                      if type(PAPER_FRESH_EPOCH_NEW[path]) is frozenset
                      else sha256(show(exact,path)).hexdigest()==PAPER_FRESH_EPOCH_NEW[path]),
                 'ARCHIVE_RUNTIME_SCOPE_CHANGED')
            continue
        if path in PAPER_HOLDING_REPLAY_NEW:
            need(paper_holding_module_verified(path,show(exact,path)),
                 'ARCHIVE_RUNTIME_SCOPE_CHANGED')
            continue
        if path in PAPER_PUBLIC_RELAY_NEW:
            allowed=PAPER_PUBLIC_RELAY_NEW[path]
            result=sha256(show(exact,path)).hexdigest()
            present=run('git','ls-tree',base,'--',path)
            if present:
                need(path=='hosted_worker/source/c11_owned_modules/paper_public_relay.py'
                     and (sha256(show(base,path)).hexdigest(),result)==('b18a91282968d3d8b8dd2987d586c85613da99ead8c940edd7031a708493c574','f71734cae6f737b15cbacc83c93c21b3ae0c71e963aef8ec5bc10ed4b4390c58'),
                     'ARCHIVE_RUNTIME_SCOPE_CHANGED')
            else:
                need(result in allowed if type(allowed) is frozenset else result==allowed,
                     'ARCHIVE_RUNTIME_SCOPE_CHANGED')
            continue
        before,after=show(base,path),show(exact,path)
        scoped=SUPERVISOR_STARTUP_ONLY.get(path)
        if scoped and sha256(before).hexdigest() in scoped[0] and sha256(after).hexdigest()==scoped[1]:
            continue
        need(startup_only_transition(path,before,after) or runtime_fault_diagnostics_transition(path,before,after)
             or late_only_transition(path,before,after)
             or late_renewal_transition(path,before,after)
             or precallback_rebind_transition(path,before,after)
             or retained_minute_prefix_transition(path,before,after)
             or terminal_five_projection_transition(path,before,after)
             or late_exact_anchor_transition(path,before,after)
             or late_prior_hour_transition(path,before,after)
             or late_incumbent_transition(path,before,after)
             or optional_snapshot_transition(path,before,after)
             or (path in PAPER_HOLDING_REPLAY_ONLY and
                 sha256(before).hexdigest() in PAPER_HOLDING_REPLAY_ONLY[path][0] and
                 sha256(after).hexdigest()==PAPER_HOLDING_REPLAY_ONLY[path][1])
             or unwired_requeue_transition(path,before,after)
             or terminal_pre_go_transition(path,before,after)
             or original_prewire_transition(path,before,after)
             or reviewed_scope_receipt_transition(path,before,after)
             or opg_native_retained_transition(path,before,after)
             or paper_public_relay_transition(path,before,after)
             or PAPER_ARCHIVE_SIZING_ONLY.get(path)==(sha256(before).hexdigest(),sha256(after).hexdigest()),
             'ARCHIVE_RUNTIME_SCOPE_CHANGED')
    old,new=checkout(base),checkout(exact)
    for target in ENTRY:
        result=describe(old,new,target)
        expected = (VOLUME_MODELED_DEPENDENCIES if fresh_modeled and target=='nov_modeled_nw5_sweep'
                    else frozenset())
        need(set(result['changed_direct_or_transitive_sources'])==expected,
             'ARCHIVE_REACHABLE_MODULE_CHANGED')
        for flag in result['unresolved']:
            need(flag.startswith('ambiguous:'),'ARCHIVE_IMPORT_NOT_CLOSED')
            module=flag.split(':',1)[1]
            before={p:v for p,v in old.items() if p.endswith('/'+module+'.py')}
            after={p:v for p,v in new.items() if p.endswith('/'+module+'.py')}
            need(len(before)>1 and before==after,'ARCHIVE_MODULE_RESOLUTION_CHANGED')


def prior_jobs(proof):
    prior=proof['baseline_run']
    attempt=proof['baseline_attempt']
    raw=gh(f'actions/runs/{prior}/attempts/{attempt}/jobs?per_page=100')
    need(len(raw['jobs'])==raw['total_count']<=100,'ARCHIVE_JOB_INVENTORY_INVALID')
    def logs(name):
        rows=[j for j in raw['jobs'] if j.get('name')==f'C11 replay ({name})']
        need(len(rows)==1 and rows[0].get('status')=='completed'
             and rows[0].get('conclusion')=='success','ARCHIVE_BASELINE_RED')
        return run('gh','api','--allow-escape-sequences',
                   API+'/actions/jobs/'+str(rows[0]['id'])+'/logs').decode()
    def check(pair):
        part, name=pair
        checked_rows(logs(name),part)
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check,enumerate(PARTS)))
    checked_october(logs('cached-stale'))


def review_protected_volume_modeled_anchor(base):
    """Re-use only the authentic fresh modeled run of the protected PR."""
    pr=gh('pulls/296')
    anchor=pr.get('merge_commit_sha')
    need(pr.get('merged') is True and type(anchor) is str and SHA.fullmatch(anchor)
         and pr.get('base',{}).get('ref')=='main'
         and pr.get('base',{}).get('repo',{}).get('full_name')==REPO
         and pr.get('head',{}).get('repo',{}).get('full_name')==REPO,
         'ARCHIVE_VOLUME_PROMOTION_MERGE_NOT_PROVED')
    # The reviewed first parent, six exact pairs, and closed input/import
    # checks are the same as the original fresh-modeled candidate admission.
    need(run('git','rev-parse',anchor+'^1').decode().strip()==VOLUME_REPLAY_BASE,
         'ARCHIVE_VOLUME_PROMOTION_FIRST_PARENT')
    verify_scope(VOLUME_REPLAY_BASE,anchor,fresh_modeled=True)
    verify_scope(anchor,base)
    proof=review_remote_base(anchor,protected_tip=base)
    exact=proof['tested_source']
    attempt=proof['baseline_attempt']
    job_result=gh(f"actions/runs/{proof['baseline_run']}/attempts/{attempt}/jobs?per_page=100")
    jobs=job_result['jobs']
    need(len(jobs)==job_result['total_count']<=100,'ARCHIVE_VOLUME_PROMOTION_JOB_INVENTORY')

    def one_job(name):
        found=[j for j in jobs if j.get('name')==name]
        need(len(found)==1 and (found[0].get('status'),found[0].get('conclusion'))==
             ('completed','success') and type(found[0].get('id')) is int,
             'ARCHIVE_VOLUME_PROMOTION_REQUIRED_JOB')
        job=found[0]
        output=run('gh','api','--allow-escape-sequences',API+'/actions/jobs/'+str(job['id'])+'/logs').decode()
        need(parse_checkout_sha(output)==exact,'ARCHIVE_VOLUME_PROMOTION_WRONG_CHECKOUT')
        return job['id'], output

    builder_id,built=one_job(BUILD)
    images=re.findall(r'(?m)^\S+ C11_EXACT_REPLAY_IMAGE (sha256:[0-9a-f]{64}) [0-9a-f]{64}\s*$',built)
    need(len(images)==1,'ARCHIVE_VOLUME_PROMOTION_IMAGE_MISSING')
    image=images[0]

    def partition(item):
        part,name=item
        job_id,log=one_job(f'C11 replay ({name})')
        row=from_job_log(log,exact,part,image,attempt)
        return dict(job_id=job_id,**row)

    with ThreadPoolExecutor(max_workers=4) as pool:
        rows=list(pool.map(partition,enumerate(PARTS)))
    need(len({r['job_id'] for r in rows})==8,'ARCHIVE_VOLUME_PROMOTION_DUPLICATE_JOB')
    return dict(protected_merge=anchor,tested_source=exact,run=proof['baseline_run'],
                attempt=attempt,image=image,build_job_id=builder_id,modeled=rows)


def review_protected_fresh_full_anchor(anchor, tip):
    """Promote only a genuinely merged same-tree full-history run, never a PR upload."""
    from c11_fresh_full_contract import FRESH_FULL_BASES, BuildBinding, approved_a1_graph
    from c11_fresh_full_actions import PASS, exact_job, marker, verify_actions
    parent=run('git','rev-parse',anchor+'^1').decode().strip()
    need(parent in FRESH_FULL_BASES,'ARCHIVE_FULL_PROMOTION_FIRST_PARENT')
    graph=approved_a1_graph(parent,anchor)
    verify_scope(anchor,tip)
    proof=review_remote_base(anchor,protected_tip=tip)
    exact=proof['tested_source']; run_id=proof['baseline_run']; attempt=proof['baseline_attempt']
    head=gh(f'actions/runs/{run_id}/attempts/{attempt}')['head_sha']
    listed=gh(f'actions/runs/{run_id}/attempts/{attempt}/jobs?per_page=100')
    jobs=listed['jobs']
    need(len(jobs)==listed['total_count']<=100,'ARCHIVE_FULL_PROMOTION_JOB_INVENTORY')
    def read(job):
        return run('gh','api','--allow-escape-sequences',API+'/actions/jobs/'+str(job)+'/logs').decode()
    _,raw=exact_job(jobs,'ARM64 full C11 Worker replay',run_id,attempt,read,head,exact)
    emitted=marker(raw,PASS)
    row=BuildBinding(**emitted['build'])
    need(row.merge==exact and row.tree==proof['baseline_tree'] and row.base==parent
         and row.run==run_id and row.attempt==attempt and row.graph==graph,
         'ARCHIVE_FULL_PROMOTION_SCOPE_MISMATCH')
    need(verify_actions(binding=row,head=head,status='completed',read=read)==emitted,
         'ARCHIVE_FULL_PROMOTION_PROOF_MISMATCH')
    return {'baseline_run':run_id,'baseline_attempt':attempt,'fresh_full_anchor':anchor}


def anchor_through_protected_lineage(base, current_receipt):
    """Reuse fresh history only when the exact archived inputs still match."""
    if base==FRESH_ANCHOR:
        need(current_receipt['baseline_run']==FRESH_RUN,'ARCHIVE_FRESH_ANCHOR_CHANGED')
        return current_receipt
    need(type(base) is str and SHA.fullmatch(base),'ARCHIVE_BAD_BASE')
    # Main itself is already independently verified. The historical result is
    # a function of the frozen inputs and reachable code, not every interim
    # commit. Compare the two immutable trees once, including the same narrow
    # launcher exceptions and transitive dependency checks as a single hop.
    lineage=run('git','rev-list','--first-parent',base).decode('ascii').splitlines()
    need(lineage and lineage[0]==base and lineage.count(FRESH_ANCHOR)==1,
         'ARCHIVE_LINEAGE_OUTSIDE_SUPPORTED_ANCHOR')
    from c11_fresh_full_contract import FRESH_FULL_BASES, approved_a1_graph
    for parent in FRESH_FULL_BASES:  # newest reviewed full run first
        if parent in lineage and (i:=lineage.index(parent))>0:
            successor=lineage[i-1]
            try:
                approved_a1_graph(parent,successor)
            except ValueError:
                pass  # Not this reviewed transition; keep the original archive law.
            else:
                # Auth failures on recognized protected evidence must not fall back.
                return review_protected_fresh_full_anchor(successor,base)
    try:
        verify_scope(FRESH_ANCHOR,base)
    except ValueError as error:
        if str(error) not in ('C11_DOC_FAST_ARCHIVE_RUNTIME_SCOPE_CHANGED',
                              'C11_DOC_FAST_ARCHIVE_REACHABLE_MODULE_CHANGED'):
            raise
        promote=review_protected_volume_modeled_anchor(base)
        # Preserve the earlier authenticated evidence for unaffected October
        # and continuous-primary. Never treat its old modeled rows as current.
        archived=review_fresh_history_anchor()
        print('C11_PROTECTED_FRESH_MODELED_BINDING_V1',json.dumps(promote,sort_keys=True))
        return dict(archived,modeled_anchor=promote['protected_merge'])
    return review_fresh_history_anchor()


def review_fresh_history_anchor():
    pr=gh('pulls/208')
    attempt=gh(f'actions/runs/{FRESH_RUN}')
    jobs=gh(f'actions/runs/{FRESH_RUN}/attempts/1/jobs?per_page=100')
    need(pr.get('merged') is True and pr.get('merge_commit_sha')==FRESH_ANCHOR
         and pr.get('base',{}).get('ref')=='main'
         and pr.get('base',{}).get('repo',{}).get('full_name')==REPO
         and attempt.get('event')=='pull_request' and attempt.get('path')==WORKFLOW
         and attempt.get('head_sha')==pr.get('head',{}).get('sha')
         and attempt.get('head_repository',{}).get('full_name')==REPO
         and attempt.get('repository',{}).get('full_name')==REPO
         and attempt.get('status')=='completed' and attempt.get('conclusion')=='success'
         and attempt.get('run_attempt')==1 and len(jobs['jobs'])==jobs['total_count']<=100,
         'ARCHIVE_FRESH_ANCHOR_RUN_NOT_TRUSTED')
    for name in (*REQ,BUILD):
        matches=[j for j in jobs['jobs'] if j.get('name')==name]
        need(len(matches)==1 and matches[0].get('status')=='completed'
             and matches[0].get('conclusion')=='success','ARCHIVE_FRESH_ANCHOR_CHECK_NOT_GREEN')
    build=next(j for j in jobs['jobs'] if j['name']==BUILD)
    log=run('gh','api','--allow-escape-sequences',API+'/actions/jobs/'+str(build['id'])+'/logs')
    tested=parse_checkout_sha(log.decode('utf-8'))
    test_tree=gh('git/commits/'+tested)
    need(test_tree.get('sha')==tested
         and pr['head']['sha'] in [p['sha'] for p in test_tree['parents']]
         and test_tree['tree']['sha']==gh('git/commits/'+FRESH_ANCHOR)['tree']['sha'],
         'ARCHIVE_FRESH_ANCHOR_TREE_MISMATCH')
    return {'baseline_run':FRESH_RUN,'baseline_attempt':1}


def select_archive_mode(base,exact):
    """Does not weaken prior reuse: the exact reviewed new workflow runs all history fresh."""
    from c11_fresh_full_contract import FRESH_FULL_BASES, approved_a1_graph
    try:
        return archive_replay_mode(base,exact),None
    except ValueError as failure:
        if base not in FRESH_FULL_BASES or str(failure) not in (
            'C11_DOC_FAST_ARCHIVE_FETCH_VALIDATION_CHANGED',
            'C11_DOC_FAST_ARCHIVE_FRESH_MODELED_SCOPE_MISMATCH',
        ):
            raise
    return 'fresh-full',approved_a1_graph(base,exact)


def main():
    try:
        exact=sys.argv[1]
        need(SHA.fullmatch(exact) and run('git','rev-parse','HEAD').decode().strip()==exact,
             'ARCHIVE_BAD_CANDIDATE')
        current=os.environ.get('GITHUB_EVENT_NAME')=='pull_request'
        parents=run('git','rev-list','--parents','-n','1',exact).decode().split()
        if current:
            need(os.environ.get('GITHUB_SHA')==exact and os.environ.get('GITHUB_BASE_REF')=='main'
                 and os.environ.get('GITHUB_REPOSITORY')==REPO and len(parents)==3,'ARCHIVE_NOT_EXACT_PR')
            base=parents[1]
        else:
            base=sys.argv[2]
        need(SHA.fullmatch(base) is not None,'ARCHIVE_BAD_BASE')
        mode,graph=select_archive_mode(base,exact)
        proof=review_remote_base(base)
        anchor=anchor_through_protected_lineage(base,proof)
        prior_jobs(anchor)
        need(gh('branches/main')['commit']['sha']==base,'ARCHIVE_PROTECTED_BASE_MOVED')
        if current:
            with open(os.environ['GITHUB_OUTPUT'],'a',encoding='ascii') as f:
                f.write(f'archived_sha={exact}\narchive_mode={mode}\n')
                if graph is not None:
                    f.write(f'fresh_full_graph={graph}\n')
        if mode=='fresh-full':
            print('C11_PROTECTED_FRESH_FULL_REQUIRED',exact,graph)
        else:
            print('C11_PROTECTED_ARCHIVE_EVIDENCE_REBOUND',exact,anchor['baseline_run'],mode)
    except (ValueError,OSError,KeyError,IndexError,TypeError,subprocess.SubprocessError) as error:
        print('C11_NO_VALID_ARCHIVE_RECEIPTS',error,file=sys.stderr)
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main())
