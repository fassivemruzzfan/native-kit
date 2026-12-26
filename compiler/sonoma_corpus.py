"""Independent, pinned inventory and per-choice witnesses for the Sonoma upstream test gate."""
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
from intel_acceptance import TARGET, require

HERE = Path(__file__).resolve().parent
SCOPES = dict(query='compiler/query', store='compiler/store_v2', arm='compiler/dev_arm64',
              x64='compiler/dev_x64', ownership='compiler/own', drive='compiler/drive/query_v2_tests.blood',
              std='std/core_tests.blood', wiring='compiler/drive/skill_drift_tests.blood')
WIRING = 'security: needs {} callers of std.os.{list_dir,exists,self_path} are rejected with service_wiring'


def names_hash(names):
    return hashlib.sha256(('\n'.join(sorted(names)) + '\n').encode('utf-8')).hexdigest()


def files_for(src, key):
    p = src/SCOPES[key]
    if p.is_file():
        return [p.relative_to(src).as_posix()]
    return sorted(x.relative_to(src).as_posix() for x in p.rglob('*.blood') if x.is_file() and
                  (x.name.endswith(('_tests.blood','_test.blood','_spec.blood')) or x.name == 'tests.blood'
                   or 'tests' in x.relative_to(p).parts[:-1]))


def corpus_plan(src, manifest):
    require(manifest.get('format') == 'native-kit-compiler-corpus-v1' and
            list(sorted(manifest['scopes'])) == sorted(SCOPES), 'incomplete pinned upstream corpus manifest')
    plan = []
    for key in SCOPES:
        entries = manifest['scopes'][key]
        files = files_for(src, key)
        require(files and files == [p for e in entries for p in e['files']],
                f'{key}: upstream source files differ from pinned corpus manifest')
        for i, e in enumerate(entries):
            require(type(e['tests']) is int and e['tests'] > 0 and re.fullmatch(r'[0-9a-f]{64}', e['direct_sha256']),
                    f'{key}: invalid pinned test roster')
            flags = ['--all-reaching'] if key == 'ownership' else ['-k', WIRING, '--exact'] if key == 'wiring' else []
            plan.append((f'{key}-{i+1:02d}', e, flags))
    return plan


def qualify_load(rec):
    require(rec.get('route') == 'query-v2' and rec.get('stage') == 'check' and rec.get('ok') is True
            and isinstance(rec.get('packages'), list) and {'blood', 'std'}.issubset(rec['packages']),
            'missing compiler or std in the test-bearing upstream source load')
    head = rec.get('head', '')
    generation = rec.get('generation')
    require(re.fullmatch(r'[0-9a-f]{64}', head) and rec.get('evaluated') == head and
            type(generation) is int and generation > 0, 'no committed upstream test source fence')
    return head, generation


def qualify_staged_then_full(staged, full):
    """Only a genuine whole-root check qualifies; staging is an ingest witness.

    The separate processes release ingestion memory before the full check.
    The complete pinned workspace has 152 unique packages. The full check
    must actually evaluate the original staged fence without a seal hit.
    """
    def packages(row):
        ps = row.get('packages')
        require(isinstance(ps, list) and len(ps) == 152 and
                all(isinstance(p, str) and p for p in ps) and len(set(ps)) == 152 and
                {'blood', 'std'}.issubset(ps), 'incomplete pinned workspace package roster')
        require(row.get('target', TARGET) == TARGET, 'wrong source-load target')
        return set(ps)
    require(staged.get('route') == 'query-v2' and staged.get('stage') == 'load' and
            staged.get('ok') is True and staged.get('roots') == '0' * 64 and
            staged.get('seal_hit') is False and type(staged.get('rechecked')) is int and
            staged['rechecked'] == 0 and type(staged.get('generation')) is int and
            staged['generation'] == 1 and re.fullmatch(r'[0-9a-f]{64}', staged.get('head', '')) and
            staged.get('evaluated') == staged['head'], 'missing genuine fresh stage-only source ingestion')
    staged_packages = packages(staged)
    fence = qualify_load(full)
    require(packages(full) == staged_packages and fence == (staged['head'], staged['generation']),
            'whole workspace or committed source fence changed between staging and check')
    require(full.get('seal_hit') is False and type(full.get('rechecked')) is int and full['rechecked'] > 0 and
            re.fullmatch(r'[0-9a-f]{64}', full.get('roots', '')) and full['roots'] != '0' * 64,
            'source stage or cached seal is not an actual full workspace check')
    return fence


def compiler_suite_result(rec, spec, fence, *, reaching=False):
    n = spec['tests']
    counters = ('listed','picked','executed','passed','failed','refused','cached','skipped','omitted','exit_code')
    require(all(type(rec.get(k)) is int and rec[k] >= 0 for k in counters), 'invalid or missing upstream counts')
    require(rec.get('route') == 'query-v2' and rec.get('target') == TARGET and rec.get('ok') is True
            and rec.get('source') == 'Default' and rec.get('requested_engine') == 'auto' and rec.get('listing') is False
            and rec.get('head') == rec.get('evaluated') == fence[0] and type(rec.get('generation')) is int
            and rec['generation'] == fence[1] and re.fullmatch(r'[0-9a-f]{64}',rec.get('compiler_hash','')),
            'wrong source fence, compiler, target or mode in upstream receipt')
    rows = rec.get('choices'); excluded = rec.get('exclusions'); refused = rec.get('refusals')
    require(isinstance(rows,list) and isinstance(excluded,list) and refused == [] and
            rec['exit_code'] == rec['listed'] == rec['cached'] == rec['failed'] == rec['refused'] == rec['omitted'] == 0
            and len(rows) == rec['picked'] == rec['passed'] == rec['executed'] >= n > 0
            and rec['skipped'] == len(excluded), 'upstream outcomes missing, listed, refused, cached, skipped silently or incomplete')
    # None of the required direct tests in the source manifest is @target/@skip. On the
    # upstream ownership --all-reaching lane only, a *transitive*, foreign-OS case may be
    # excluded with the typed planner's precise mismatch. The complete direct set must still run.
    for ex in excluded:
        require(reaching and isinstance(ex,dict) and isinstance(ex.get('name'),str) and ex['name'] and
                re.fullmatch(r'target os mismatch \(requires (?:linux|windows|wasm)(?:, (?:linux|windows|wasm))*\)',
                             ex.get('why','')), 'unreviewed upstream exclusion')
    present = []; ids = set(); engines = Counter(); cases = 0
    for c in rows:
        require(isinstance(c,dict) and isinstance(c.get('id'),str) and c['id'] and c['id'] not in ids
                and isinstance(c.get('name'),str) and c['name'] and type(c.get('depth')) is int and c['depth'] >= 0
                and c.get('cached') is False and c.get('refusal') == '' and type(c.get('cases')) is int and c['cases'] > 0,
                'duplicate, cached, empty or refused upstream choice')
        ids.add(c['id'])
        if c['depth'] == 0 and c.get('reason') == 'Direct':
            present.append(c['name'])
        else:
            require(reaching and c.get('reason') in ('TransitiveDef','ForcedAll','ContractEdge','ImplEdge','DeriveEdge','AbsenceEdge'),
                    'unexpected nondeclaration choice in focused upstream tests')
        o = c.get('observation')
        require(isinstance(o,dict) and o.get('stop') == 'Complete' and o.get('budget_reached') is False and
                type(o.get('ran')) is int and o['ran'] == c['cases'] and o.get('engine') in ('native','vm'),
                'upstream test has no complete uncached invocation')
        # The upstream auto policy legitimately permits a pure default VM case to cut over to native.
        require((o.get('cutover') == '' and o['engine'] == c.get('engine')) or
                (isinstance(o.get('cutover'),str) and bool(o['cutover']) and c.get('engine') == 'vm' and
                 o['engine'] == 'native' and c.get('tier') in ('Pure','TargetPure','Sandboxed') and c.get('tape') is False
                 and c.get('fibers') is False and c.get('process') is False), 'invalid auto-engine observation')
        cases += o['ran']; engines[o['engine']] += 1
    require(len(present) == len(set(present)) == n and names_hash(present) == spec['direct_sha256'],
            'direct test identities do not match independently parsed pinned declarations')
    return dict(direct=n, direct_sha256=spec['direct_sha256'], executed=len(rows), executed_cases=cases,
                transitive=len(rows)-n, skipped=len(excluded), engines=dict(engines), compiler_hash=rec['compiler_hash'])
