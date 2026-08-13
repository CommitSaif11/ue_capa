"""
Step 7 — Extract NR_IEComponents and MRDC_IEComponents.
Flatten the ASN.1 tree into key/value pairs matching golden shape.
"""

import json
import re
import sys
from pathlib import Path
from collections import OrderedDict

sys.path.insert(0, str(Path(__file__).resolve().parent))
from extract_ca_deterministic import tokenize, find_list_text

PROJECT = Path(__file__).resolve().parent.parent.parent

# ---------------------------------------------------------------------------
# Extended parser that preserves CHOICE tags
# ---------------------------------------------------------------------------

class IEParser:
    def __init__(self, text):
        self.tokens = list(tokenize(text))
        self.pos = 0

    def peek(self, offset=0):
        p = self.pos + offset
        return self.tokens[p] if p < len(self.tokens) else ('EOF', '')

    def consume(self, expected_type=None):
        t = self.tokens[self.pos]
        if expected_type and t[0] != expected_type:
            raise ValueError(f"Expected {expected_type}, got {t} at pos {self.pos}")
        self.pos += 1
        return t

    def parse_block_contents(self):
        items = []
        while self.peek()[0] not in ('RBRACE', 'EOF'):
            if self.peek()[0] == 'LBRACE':
                self.consume('LBRACE')
                inner = self.parse_block_contents()
                self.consume('RBRACE')
                items.append(('anon_block', inner))
                if self.peek()[0] == 'COMMA':
                    self.consume()
                continue

            name_tok = self.consume('STRING')
            name = name_tok[1]
            nxt = self.peek()

            if nxt[0] == 'COLON':
                self.consume('COLON')
                if self.peek()[0] == 'LBRACE':
                    self.consume('LBRACE')
                    inner = self.parse_block_contents()
                    self.consume('RBRACE')
                    items.append(('field', name, ('block', inner)))
                else:
                    val = self.consume('STRING')[1]
                    items.append(('field', name, ('scalar', val)))
                if self.peek()[0] == 'COMMA':
                    self.consume()
            elif nxt[0] == 'LBRACE':
                self.consume('LBRACE')
                inner = self.parse_block_contents()
                self.consume('RBRACE')
                items.append(('field', name, ('block', inner)))
                if self.peek()[0] == 'COMMA':
                    self.consume()
            elif nxt[0] == 'STRING':
                val = self.consume('STRING')[1]
                if val == 'CONTAINING' and self.peek()[0] == 'LBRACE':
                    self.consume('LBRACE')
                    inner = self.parse_block_contents()
                    self.consume('RBRACE')
                    items.append(('field', name, ('block', inner)))
                elif self.peek()[0] == 'COLON':
                    # CHOICE: name tag : value_or_block
                    tag = val
                    self.consume('COLON')
                    if self.peek()[0] == 'LBRACE':
                        self.consume('LBRACE')
                        inner = self.parse_block_contents()
                        self.consume('RBRACE')
                        # Wrap as name -> block containing tag -> block
                        items.append(('field', name, ('block', [('field', tag, ('block', inner))])))
                    else:
                        chosen_val = self.consume('STRING')[1]
                        # name.tag = chosen_val
                        items.append(('field', name, ('block', [('field', tag, ('scalar', chosen_val))])))
                else:
                    items.append(('field', name, ('scalar', val)))
                if self.peek()[0] == 'COMMA':
                    self.consume()
            elif nxt[0] in ('COMMA', 'RBRACE', 'EOF'):
                items.append(('bare', name))
                if self.peek()[0] == 'COMMA':
                    self.consume()
            else:
                raise ValueError(f"Unexpected after '{name}': {nxt} at pos {self.pos}")

        return items


def ie_parse(text):
    p = IEParser(text)
    return p.parse_block_contents()


# ---------------------------------------------------------------------------
# Flatten parsed tree into list of (key, value) pairs
# ---------------------------------------------------------------------------

KEY_RENAMES = {
    'maxNumberConfiguredTCIstatesPerCC': 'maxNumberConfiguredTCI-StatesPerCC',
}


def normalize_key(key):
    parts = key.split('.')
    parts = [KEY_RENAMES.get(p, p) for p in parts]
    return '.'.join(parts)


def normalize_value(val):
    m = re.match(r"^'(.*)'[BbHh]$", val, re.DOTALL)
    if m:
        return m.group(1).replace(' ', '')
    if val == 'TRUE':
        return 'true'
    if val == 'FALSE':
        return 'false'
    return val


# ---------------------------------------------------------------------------
# Handle repeated field names (e.g. appliedFreqBandListFilter has multiple
# "bandInformationNR" fields) — detect and index them
# ---------------------------------------------------------------------------

def flatten(items, prefix):
    """Flatten parsed ASN.1 items into (key, value) pairs with dotted paths."""
    results = []
    list_counter = {}
    # Fields that repeat under the same parent (e.g. multiple "nr : {...}"
    # CHOICE entries inside a single "bandList {...}" block) are indexed on
    # the parent key: "bandList[0].nr...", "bandList[1].nr...", matching
    # golden's convention for repeated-band combo lists.
    field_name_counts = {}
    for item in items:
        if item[0] == 'field':
            field_name_counts[item[1]] = field_name_counts.get(item[1], 0) + 1

    for item in items:
        if item[0] == 'field':
            name = item[1]
            val = item[2]
            if field_name_counts[name] > 1:
                idx = list_counter.get(prefix, 0)
                list_counter[prefix] = idx + 1
                base_key = f"{prefix}[{idx}]" if prefix else f"[{idx}]"
                key = f"{base_key}.{name}"
            else:
                key = f"{prefix}.{name}" if prefix else name
            if val[0] == 'scalar':
                results.append((normalize_key(key), normalize_value(val[1])))
            elif val[0] == 'block':
                inner = val[1]
                if not inner:
                    results.append((key, ''))
                else:
                    results.extend(flatten(inner, key))
        elif item[0] == 'anon_block':
            inner = item[1]
            idx = list_counter.get(prefix, 0)
            list_counter[prefix] = idx + 1
            key = f"{prefix}[{idx}]"
            if not inner:
                results.append((key, ''))
            elif all(i[0] == 'bare' for i in inner):
                for j, bi in enumerate(inner):
                    bkey = f"{prefix}[{idx + j}]"
                    results.append((bkey, normalize_value(bi[1])))
                list_counter[prefix] = idx + len(inner)
            else:
                results.extend(flatten(inner, key))
        elif item[0] == 'bare':
            idx = list_counter.get(prefix, 0)
            list_counter[prefix] = idx + 1
            key = f"{prefix}[{idx}]"
            results.append((key, normalize_value(item[1])))

    return results


# ---------------------------------------------------------------------------
# Extract sections from NR capability tree
# ---------------------------------------------------------------------------

NR_SECTIONS = [
    'accessStratumRelease',
    'pdcp-Parameters',
    'rlc-Parameters',
    'mac-Parameters',
    'phy-Parameters',
    'rf-Parameters',
    'measAndMobParameters',
    'fr1-Add-UE-NR-Capabilities',
    'fr2-Add-UE-NR-Capabilities',
    'featureSets',
    'nonCriticalExtension',
    'lateNonCriticalExtension',
]

RF_INCLUDED_SUBTREES = [
    'supportedBandListNR',
    'supportedBandCombinationList-v1540',
    'supportedBandCombinationList-v1560',
    'supportedBandCombinationList-v1610',
    'supportedBandCombinationList-v1630',
    'supportedBandCombinationList-UplinkTxSwitch-r16',
    'extendedBand-n77-r16',
]


def find_capability_block(full_text, capability_anchor):
    """Find the { ... } block for a capability anchor, return (start, end) of inner content."""
    cap_idx = full_text.find(capability_anchor)
    if cap_idx < 0:
        return None, None
    brace_idx = full_text.find('{', cap_idx)
    if brace_idx < 0:
        return None, None
    depth = 0
    i = brace_idx
    while i < len(full_text):
        if full_text[i] == '{':
            depth += 1
        elif full_text[i] == '}':
            depth -= 1
            if depth == 0:
                return brace_idx + 1, i
        i += 1
    return None, None


def extract_subtree_text(full_text, start, end, name):
    """Find 'name { ... }' or 'name value' within text[start:end]."""
    region = full_text[start:end]
    pattern = re.escape(name) + r'\s*\{'
    m = re.search(pattern, region)
    if m:
        brace_start = start + m.end() - 1
        depth = 0
        i = brace_start
        while i < len(full_text):
            if full_text[i] == '{':
                depth += 1
            elif full_text[i] == '}':
                depth -= 1
                if depth == 0:
                    return full_text[start + m.start():i + 1]
            i += 1
    else:
        pattern2 = re.escape(name) + r"\s+'[^']*'[BbHh]"
        m2 = re.search(pattern2, region)
        if m2:
            return region[m2.start():m2.end()]
        pattern3 = re.escape(name) + r'\s+(\S+)'
        m3 = re.search(pattern3, region)
        if m3:
            return region[m3.start():m3.end()]
    return None


def parse_subtree(text):
    """Parse a subtree text like 'name { ... }' or 'name value' into flattened entries."""
    items = ie_parse(text)
    if not items:
        return []
    pairs = flatten(items, '')
    results = []
    for key, value in pairs:
        if key.startswith('.'):
            key = key[1:]
        results.append({'key': key, 'value': value})
    return results


def extract_nr_ie(text):
    cap_start, cap_end = find_capability_block(text, 'value UE-NR-Capability')
    if cap_start is None:
        return OrderedDict((s, []) for s in NR_SECTIONS)

    # Parse the whole capability block once, respecting real nesting/CONTAINING
    # boundaries. Needed for 'nonCriticalExtension' / 'lateNonCriticalExtension':
    # a naive regex search for "nonCriticalExtension {" can match a *nested*
    # occurrence inside "lateNonCriticalExtension CONTAINING { nonCriticalExtension
    # {...} }" if that text happens to appear earlier than the real top-level
    # 'nonCriticalExtension' field — mis-routing its content into the wrong
    # section. Looking the field up in the properly-nested top-level items
    # avoids that collision entirely.
    top_items = ie_parse(text[cap_start:cap_end])

    def get_top_field_items(name):
        for item in top_items:
            if item[0] == 'field' and item[1] == name and item[2][0] == 'block':
                return item[2][1]
        return None

    result = OrderedDict()
    for section in NR_SECTIONS:
        if section == 'rf-Parameters':
            # Parse rf-Parameters selectively
            rf_text = extract_subtree_text(text, cap_start, cap_end, 'rf-Parameters')
            if rf_text is None:
                result[section] = []
                continue
            rf_items = ie_parse(rf_text)
            rf_block = None
            for item in rf_items:
                if item[0] == 'field' and item[1] == 'rf-Parameters' and item[2][0] == 'block':
                    rf_block = item[2][1]
                    break
            if rf_block is None:
                result[section] = []
                continue

            entries = []
            for subtree_name in RF_INCLUDED_SUBTREES:
                sub_items = []
                for item in rf_block:
                    if item[0] == 'field' and item[1] == subtree_name:
                        sub_items.append(item)
                if sub_items:
                    for item in sub_items:
                        pairs = flatten([item], 'rf-Parameters')
                        for key, value in pairs:
                            entries.append({'key': key, 'value': value})
            result[section] = entries
        elif section in ('nonCriticalExtension', 'lateNonCriticalExtension'):
            inner = get_top_field_items(section)
            if inner is None:
                result[section] = []
            else:
                pairs = flatten(inner, section)
                entries = [{'key': key, 'value': value} for key, value in pairs]
                result[section] = entries
        else:
            st = extract_subtree_text(text, cap_start, cap_end, section)
            if st is None:
                result[section] = []
            else:
                result[section] = parse_subtree(st)
    return result


EUTRA_SECTIONS = [
    'accessStratumRelease',
    'ue-Category',
    'pdcp-Parameters',
    'phyLayerParameters',
    'rf-Parameters',
    'measParameters',
    'featureGroupIndicators',
    'interRAT-Parameters',
    'nonCriticalExtension',
]

EUTRA_RF_INCLUDED_SUBTREES = [
    'supportedBandListEUTRA',
]


def extract_eutra_ie(text):
    cap_start, cap_end = find_capability_block(text, 'value UE-EUTRA-Capability')
    if cap_start is None:
        return None

    result = OrderedDict()
    for section in EUTRA_SECTIONS:
        if section == 'rf-Parameters':
            rf_text = extract_subtree_text(text, cap_start, cap_end, 'rf-Parameters')
            if rf_text is None:
                result[section] = []
                continue
            rf_items = ie_parse(rf_text)
            rf_block = None
            for item in rf_items:
                if item[0] == 'field' and item[1] == 'rf-Parameters' and item[2][0] == 'block':
                    rf_block = item[2][1]
                    break
            if rf_block is None:
                result[section] = []
                continue
            entries = []
            for subtree_name in EUTRA_RF_INCLUDED_SUBTREES:
                for item in rf_block:
                    if item[0] == 'field' and item[1] == subtree_name:
                        pairs = flatten([item], 'rf-Parameters')
                        for key, value in pairs:
                            entries.append({'key': key, 'value': value})
            result[section] = entries
        else:
            st = extract_subtree_text(text, cap_start, cap_end, section)
            if st is None:
                result[section] = []
            else:
                result[section] = parse_subtree(st)
    return result


MRDC_TOPLEVEL_SECTIONS = [
    'measAndMobParametersMRDC',
    'generalParametersMRDC',
]

MRDC_RF_INCLUDED_SUBTREES = [
    'supportedBandCombinationList-v1540',
    'supportedBandCombinationList-v1560',
    'supportedBandCombinationList-v1590',
    'supportedBandCombinationList-v1610',
]


def extract_mrdc_ie(text):
    result = OrderedDict()
    cap_start, cap_end = find_capability_block(text, 'value UE-MRDC-Capability')
    if cap_start is None:
        result['rf-ParametersMRDC'] = []
        return result

    for section in MRDC_TOPLEVEL_SECTIONS:
        st = extract_subtree_text(text, cap_start, cap_end, section)
        if st is None:
            continue
        entries = parse_subtree(st)
        if entries:
            result[section] = entries

    st = extract_subtree_text(text, cap_start, cap_end, 'rf-ParametersMRDC')
    if st is None:
        result['rf-ParametersMRDC'] = []
    else:
        mrdc_items = ie_parse(st)
        mrdc_block = None
        for item in mrdc_items:
            if item[0] == 'field' and item[1] == 'rf-ParametersMRDC' and item[2][0] == 'block':
                mrdc_block = item[2][1]
                break
        if mrdc_block is None:
            result['rf-ParametersMRDC'] = []
        else:
            entries = []
            for subtree_name in MRDC_RF_INCLUDED_SUBTREES:
                for item in mrdc_block:
                    if item[0] == 'field' and item[1] == subtree_name:
                        pairs = flatten([item], 'rf-ParametersMRDC')
                        for key, value in pairs:
                            entries.append({'key': normalize_key(key), 'value': value})
            result['rf-ParametersMRDC'] = entries
    return result


def run(sample_name, project_root=None):
    root = project_root or PROJECT
    log_path = list(root.glob(f'data/inputs/{sample_name}*.txt'))[0]
    with open(log_path) as f:
        text = f.read()

    nr_ie = extract_nr_ie(text)
    mrdc_ie = extract_mrdc_ie(text)
    eutra_ie = extract_eutra_ie(text)

    output = {
        'NR_IEComponents': nr_ie,
        'MRDC_IEComponents': mrdc_ie,
    }
    if eutra_ie is not None:
        output['EUTRA_IEComponents'] = eutra_ie

    out_path = root / 'data' / 'work' / f'ie_components_{sample_name}.json'
    with open(out_path, 'w') as f:
        json.dump(output, f, indent=2)

    total = sum(len(v) for v in nr_ie.values()) + sum(len(v) for v in mrdc_ie.values())
    if eutra_ie:
        total += sum(len(v) for v in eutra_ie.values())
    print(f"Wrote {total} entries to {out_path}")
    for sec, items in nr_ie.items():
        print(f"  NR  {sec}: {len(items)}")
    for sec, items in mrdc_ie.items():
        print(f"  MRDC {sec}: {len(items)}")
    if eutra_ie:
        for sec, items in eutra_ie.items():
            print(f"  EUTRA {sec}: {len(items)}")

    # Verify against golden
    golden_path = root / 'data' / 'expected' / f'{sample_name}_output.json'
    if golden_path.exists():
        print(f"\n{'='*60}")
        print("VERIFICATION vs GOLDEN")
        print(f"{'='*60}")
        verify(output, golden_path)

    return output


def verify(output, golden_path):
    with open(golden_path) as f:
        golden = json.load(f)
    cap = golden['capabilitiesList'][0]
    golden_nr = cap.get('NR_IEComponents', {})
    golden_mrdc = cap.get('MRDC_IEComponents', {})
    golden_eutra = cap.get('EUTRA_IEComponents', {})

    total_missing = 0
    total_extra = 0
    total_mismatch = 0

    for component_name, golden_sections in [('NR_IEComponents', golden_nr), ('MRDC_IEComponents', golden_mrdc), ('EUTRA_IEComponents', golden_eutra)]:
        my_sections = output.get(component_name, {})
        all_section_names = set(list(golden_sections.keys()) + list(my_sections.keys()))

        for sec in sorted(all_section_names):
            g_items = golden_sections.get(sec, [])
            m_items = my_sections.get(sec, [])

            g_set = {(e['key'], e['value']) for e in g_items}
            m_set = {(e['key'], e['value']) for e in m_items}

            g_keys = {e['key'] for e in g_items}
            m_keys = {e['key'] for e in m_items}

            missing_keys = g_keys - m_keys
            extra_keys = m_keys - g_keys
            common_keys = g_keys & m_keys

            g_by_key = {e['key']: e['value'] for e in g_items}
            m_by_key = {e['key']: e['value'] for e in m_items}

            mismatches = []
            for k in sorted(common_keys):
                if g_by_key[k] != m_by_key[k]:
                    mismatches.append((k, g_by_key[k], m_by_key[k]))

            print(f"\n  {component_name}.{sec}:")
            print(f"    golden={len(g_items)}  mine={len(m_items)}")
            print(f"    missing={len(missing_keys)}  extra={len(extra_keys)}  value_mismatch={len(mismatches)}")

            if missing_keys:
                for k in sorted(missing_keys)[:10]:
                    print(f"      MISSING: {k} = {g_by_key[k]}")
            if extra_keys:
                for k in sorted(extra_keys)[:10]:
                    print(f"      EXTRA:   {k} = {m_by_key[k]}")
            if mismatches:
                for k, gv, mv in mismatches[:10]:
                    print(f"      MISMATCH: {k}: golden={gv}  mine={mv}")

            total_missing += len(missing_keys)
            total_extra += len(extra_keys)
            total_mismatch += len(mismatches)

    print(f"\n{'='*60}")
    print(f"TOTAL: missing={total_missing}  extra={total_extra}  value_mismatch={total_mismatch}")
    print(f"{'='*60}")


if __name__ == '__main__':
    sample = sys.argv[1] if len(sys.argv) > 1 else 'Sample4'
    run(sample)
