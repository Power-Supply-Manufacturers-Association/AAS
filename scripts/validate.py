#!/usr/bin/env python3
"""Validate AAS schemas + examples against the PSMA cross-repo registry.

Four gates:
  1. every AAS schema meta-validates AND every $ref it contains resolves
     against the cross-repo registry (catches dangling refs);
  2. each examples/*.json validates against AAS.json;
  3. each example is also a valid PEAS document (the `analog` branch);
  4. negative cases: mutations of the examples that the schema MUST reject
     (each must FAIL), with positive controls that must still pass.

NOTE: gate 3: PEAS citizenship (PEAS has the `analog` branch; a skip is a FAILURE).
not something to silence.
"""
import copy
import glob
import json
import os
import sys

from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from referencing.exceptions import Unresolvable

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PSMA = os.path.dirname(HERE)


def load_all():
    resources = []
    for repo in ("PEAS", "MAS", "CAS", "SAS", "RAS", "CONAS", "CTAS", "AAS", "TDAS", "EMAS", "TMAS", "FAS", "RFAS", "TAS", "CIAS", "COAS"):
        # AAS's own schemas come from the tree this script lives in (HERE), so the gate measures a
        # worktree's schemas and not the main checkout's; the siblings come from the parent directory.
        base = HERE if repo == "AAS" else os.path.join(PSMA, repo)
        pat = os.path.join(base, "schemas", "**", "*.json")
        for f in glob.glob(pat, recursive=True):
            try:
                doc = json.load(open(f))
            except (json.JSONDecodeError, OSError):
                continue
            if "$id" in doc:
                resources.append((doc["$id"], Resource.from_contents(doc)))
    return Registry().with_resources(resources)


def iter_refs(node):
    """Yield every $ref string anywhere in a schema document."""
    if isinstance(node, dict):
        for k, v in node.items():
            if k == "$ref" and isinstance(v, str):
                yield v
            else:
                yield from iter_refs(v)
    elif isinstance(node, list):
        for item in node:
            yield from iter_refs(item)


def _mutate(doc, path, value):
    """Return a deep copy of doc with value set at path (list of keys); value
    DELETE removes the key."""
    out = copy.deepcopy(doc)
    node = out
    for k in path[:-1]:
        node = node[k]
    if value is DELETE:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return out


DELETE = object()
OPA_EL = ["operationalAmplifier", "manufacturerInfo", "datasheetInfo", "electrical"]
PGA_EL = ["programmableGainAmplifier", "manufacturerInfo", "datasheetInfo", "electrical"]
OPA_MI = ["operationalAmplifier", "manufacturerInfo"]
OPA_DS = OPA_MI + ["datasheetInfo"]
CMP_EL = ["comparator", "manufacturerInfo", "datasheetInfo", "electrical"]
ADC_EL = ["adc", "manufacturerInfo", "datasheetInfo", "electrical"]
SW_EL = ["analogSwitch", "manufacturerInfo", "datasheetInfo", "electrical"]
SW_DS = ["analogSwitch", "manufacturerInfo", "datasheetInfo"]
SW_CFG = SW_EL + ["switchConfiguration"]
SW_COMB = SW_EL + ["enableCombination"]
SW_PINS = SW_DS + ["pinout"]
SW_OE = SW_PINS + [0]       # dual-enable example, pin 1: OE, enable, activeHigh
SW_OE_BAR = SW_PINS + [18]  # dual-enable example, pin 19: OE-bar, enable, activeLow
DUAL = "sn74cbt3345c-dual-enable-bus-switch.json"
DAC_MI = ["dac", "manufacturerInfo"]
DAC_DS = DAC_MI + ["datasheetInfo"]
DAC_EL = DAC_DS + ["electrical"]
DAC_EV = DAC_DS + ["provenance", 1]  # the entry that lists electrical.architecture
AIO = ["analogInputOutput"]
AIO_EL = AIO + ["manufacturerInfo", "datasheetInfo", "electrical"]
AIO_ADC = AIO_EL + ["adc"]
AIO_DAC = AIO_EL + ["dac"]
AIO_FILE = "ad7569-analog-io.json"
# the six blocks an analog I/O part may carry once at part level or per converter, never both
AIO_SHARED = {"referenceSource": "internal", "referenceVoltage": {"nominal": 2.5}, "digitalInterface": ["SPI"],
              "supply": {"minimumSupplyVoltage": 4.5}, "digitalSupplyVoltage": 5, "powerConsumption": 0.07}


def _buffer(**electrical):
    """Mutations that turn the op-amp example into a buffer with these electricals."""
    return [(["operationalAmplifier"], DELETE), (["inputs", "designRequirements"], {"deviceType": "buffer"}),
            (["buffer"], {"manufacturerInfo": {"name": "Texas Instruments", "datasheetInfo": {
                "part": {"partNumber": "BUF634A"}, "electrical": electrical}}})]


def _aio_one_home():
    """A shared block at part level and again in a half: 6 keys x 2 halves, each must be rejected."""
    return [(f"analog I/O {key} at part level and again in the {name} half", AIO_FILE,
             [(AIO_EL + [key], value), (half + [key], value)], False)
            for key, value in AIO_SHARED.items() for name, half in (("ADC", AIO_ADC), ("DAC", AIO_DAC))]


def _aio_per_converter():
    """Mutations that move every shared block of the example out of part level into both halves."""
    muts = [(AIO_EL + [key], DELETE) for key in ("referenceSource", "referenceVoltage", "digitalInterface", "supply")]
    for half in (AIO_ADC, AIO_DAC):
        muts += [(half + [key], value) for key, value in AIO_SHARED.items()]
    return muts


def negative_cases():
    """(label, example file, [(path, value), ...], must_be_valid)."""
    return [
        # positive controls: the mutation machinery itself and the phase-1 rule
        ("control: unmodified VFA example", "opa192-precision-opamp.json", [], True),
        ("control: unmodified CFA example", "ths3201-current-feedback-opamp.json", [], True),
        ("control: unmodified continuous VGA example", "lmh6504-variable-gain-amplifier.json", [], True),
        ("control: deprecated architecture currentFeedback without feedbackTopology (phase 1, unmigrated record)",
         "opa192-precision-opamp.json",
         [(OPA_EL + ["architecture"], "currentFeedback"), (OPA_EL + ["feedbackTopology"], DELETE)], True),
        ("control: continuousAndDiscrete PGA keeps gainValues",
         "lmh6504-variable-gain-amplifier.json",
         [(PGA_EL + ["gainControl"], "continuousAndDiscrete"), (PGA_EL + ["gainValues"], [1, 10])], True),
        # negatives: each must be rejected
        ("CFA field (transimpedance) on a voltage-feedback op amp", "opa192-precision-opamp.json",
         [(OPA_EL + ["transimpedance"], 1e6)], False),
        ("CFA field (transimpedance) on an op amp with no feedbackTopology", "opa192-precision-opamp.json",
         [(OPA_EL + ["feedbackTopology"], DELETE), (OPA_EL + ["transimpedance"], 1e6)], False),
        ("gainBandwidthProduct on a current-feedback op amp", "ths3201-current-feedback-opamp.json",
         [(OPA_EL + ["gainBandwidthProduct"], 1.8e9)], False),
        ("openLoopGain on a current-feedback op amp", "ths3201-current-feedback-opamp.json",
         [(OPA_EL + ["openLoopGain"], 119)], False),
        ("FDA field (vocmSelfBiased) on a single-ended op amp", "opa192-precision-opamp.json",
         [(OPA_EL + ["vocmSelfBiased"], True)], False),
        ("architecture currentFeedback contradicting feedbackTopology voltageFeedback", "opa192-precision-opamp.json",
         [(OPA_EL + ["architecture"], "currentFeedback")], False),
        ("architecture fullyDifferential contradicting outputConfiguration singleEnded", "opa192-precision-opamp.json",
         [(OPA_EL + ["architecture"], "fullyDifferential")], False),
        ("distortionPoint with a positive dBc", "ths3201-current-feedback-opamp.json",
         [(OPA_EL + ["harmonicDistortion"], [{"frequency": 1e7, "secondHarmonic": 69}])], False),
        ("continuous PGA with gainValues", "lmh6504-variable-gain-amplifier.json",
         [(PGA_EL + ["gainValues"], [1, 2, 4])], False),
        ("continuous PGA with a digitalInterface", "lmh6504-variable-gain-amplifier.json",
         [(PGA_EL + ["digitalInterface"], ["SPI"])], False),
        ("continuous-gain field (maximumGain) on a discrete PGA", "lmh6504-variable-gain-amplifier.json",
         [(PGA_EL + ["gainControl"], "discrete"), (PGA_EL + ["maximumGain"], 10)], False),
        ("designRequirements gainControl seed under deviceType operationalAmplifier", "opa192-precision-opamp.json",
         [(["inputs", "designRequirements", "gainControl"], "continuous")], False),
        ("designRequirements feedbackTopology seed under deviceType programmableGainAmplifier",
         "lmh6504-variable-gain-amplifier.json",
         [(["inputs", "designRequirements", "feedbackTopology"], "currentFeedback")], False),
        # the PEAS bases: what they add is accepted, each extension stays sealed, each fact has one home
        ("control: part.aecQualification with a grade", "opa192-precision-opamp.json",
         [(OPA_DS + ["part", "aecQualification"], {"standard": "Q100", "grade": 1})], True),
        ("part.aecQualification without the standard", "opa192-precision-opamp.json",
         [(OPA_DS + ["part", "aecQualification"], {"grade": 1})], False),
        ("control: thermal.storageTemperature", "opa192-precision-opamp.json",
         [(OPA_DS + ["thermal", "storageTemperature"], {"minimum": -65, "maximum": 150})], True),
        ("mechanical.pinout beside datasheetInfo.pinout's home", "opa192-precision-opamp.json",
         [(OPA_DS + ["mechanical"], {"pinout": [{"pin": "1", "function": "output"}]})], False),
        ("manufacturerInfo.provenance", "opa192-precision-opamp.json",
         [(OPA_MI + ["provenance"], [{"source": "manufacturerDatasheet"}])], False),
        ("unknown key in manufacturerInfo", "opa192-precision-opamp.json", [(OPA_MI + ["unknownKey"], 1)], False),
        ("unknown key in part", "opa192-precision-opamp.json", [(OPA_DS + ["part", "unknownKey"], 1)], False),
        ("unknown key in thermal", "opa192-precision-opamp.json", [(OPA_DS + ["thermal", "unknownKey"], 1)], False),
        ("control: mechanical with a base key", "opa192-precision-opamp.json",
         [(OPA_DS + ["mechanical"], {"length": {"nominal": 0.005}, "case": "SOIC-8"})], True),
        ("unknown key in mechanical", "opa192-precision-opamp.json",
         [(OPA_DS + ["mechanical"], {"length": {"nominal": 0.005}, "unknownKey": 1})], False),
        ("control: schemaVersion on a full document", "opa192-precision-opamp.json",
         [(["schemaVersion"], "1.0.0")], True),
        ("control: schemaVersion on a bare component", "opa192-precision-opamp.json",
         [(["schemaVersion"], "1.0.0"), (["inputs"], DELETE), (["outputs"], DELETE)], True),
        ("schemaVersion as a number", "opa192-precision-opamp.json", [(["schemaVersion"], 1)], False),
        ("inputs without outputs", "opa192-precision-opamp.json", [(["outputs"], DELETE)], False),
        # comparator reference, op-amp switches, buffer rail-to-rail, converter reference with tolerance
        ("control: comparator with an integrated reference", "tlv3201-comparator.json",
         [(CMP_EL + ["integratedReference"], True),
          (CMP_EL + ["referenceVoltage"], {"minimum": 0.392, "nominal": 0.4, "maximum": 0.408})], True),
        ("control: comparator stated without a reference", "tlv3201-comparator.json",
         [(CMP_EL + ["integratedReference"], False)], True),
        ("comparator referenceVoltage without integratedReference", "tlv3201-comparator.json",
         [(CMP_EL + ["referenceVoltage"], {"nominal": 0.4})], False),
        ("comparator referenceVoltage with integratedReference false", "tlv3201-comparator.json",
         [(CMP_EL + ["integratedReference"], False), (CMP_EL + ["referenceVoltage"], {"nominal": 0.4})], False),
        ("comparator referenceVoltage as a bare number", "tlv3201-comparator.json",
         [(CMP_EL + ["integratedReference"], True), (CMP_EL + ["referenceVoltage"], 0.4)], False),
        ("comparator integratedReference as a string", "tlv3201-comparator.json",
         [(CMP_EL + ["integratedReference"], "yes")], False),
        ("control: op amp with integratedSwitches", "opa192-precision-opamp.json",
         [(OPA_EL + ["integratedSwitches"], True)], True),
        ("op amp integratedSwitches as a count", "opa192-precision-opamp.json",
         [(OPA_EL + ["integratedSwitches"], 2)], False),
        ("op amp railToRailInput as a string", "opa192-precision-opamp.json",
         [(OPA_EL + ["railToRailInput"], "yes")], False),
        ("control: buffer with rail-to-rail input and output", "opa192-precision-opamp.json",
         _buffer(railToRailInput=True, railToRailOutput=False), True),
        ("buffer railToRailOutput as a number", "opa192-precision-opamp.json", _buffer(railToRailOutput=1), False),
        ("unknown key in the buffer electricals", "opa192-precision-opamp.json", _buffer(unknownKey=1), False),
        ("control: ADC referenceVoltage with a tolerance", "ads1115-adc.json",
         [(ADC_EL + ["referenceVoltage"], {"nominal": 2.048})], True),
        ("ADC referenceVoltage as a bare number", "ads1115-adc.json", [(ADC_EL + ["referenceVoltage"], 2.048)], False),
        # ADC architecture: subranging is a value of its own; the enum stays a closed list of fixed strings
        ("control: ADC architecture subranging", "ad678-subranging-adc.json", [], True),
        ("ADC architecture as the sheet's phrase (recursive subranging)", "ad678-subranging-adc.json",
         [(ADC_EL + ["architecture"], "recursive subranging")], False),
        ("ADC architecture in another case (Subranging)", "ad678-subranging-adc.json",
         [(ADC_EL + ["architecture"], "Subranging")], False),
        ("ADC architecture as an empty string", "ad678-subranging-adc.json",
         [(ADC_EL + ["architecture"], "")], False),
        ("ADC without an architecture", "ad678-subranging-adc.json",
         [(ADC_EL + ["architecture"], DELETE)], False),
        # analog switch configuration: SPST-NO-NC (both kinds in one package) is a value of its own; the enum stays
        # a closed list of fixed strings and the field stays required
        ("control: analog switch configuration SPST-NO-NC", "tmux1123-mixed-spst-analog-switch.json", [], True),
        ("analog switch configuration with a slash (SPST-NO/NC)", "tmux1123-mixed-spst-analog-switch.json",
         [(SW_EL + ["switchConfiguration"], "SPST-NO/NC")], False),
        ("analog switch configuration without the kind (SPST)", "tmux1123-mixed-spst-analog-switch.json",
         [(SW_EL + ["switchConfiguration"], "SPST")], False),
        ("analog switch configuration in another case (spst-no-nc)", "tmux1123-mixed-spst-analog-switch.json",
         [(SW_EL + ["switchConfiguration"], "spst-no-nc")], False),
        ("analog switch without a configuration", "tmux1123-mixed-spst-analog-switch.json",
         [(SW_EL + ["switchConfiguration"], DELETE)], False),
        # analog switch with two or more enable inputs for all its switches: enableCombination says whether any or
        # all of them must be asserted. The enable inputs and their active levels are the pinout entries with function
        # 'enable' and their polarity; the schema allows only the switchConfiguration that follows from the three
        # (state with every enable input low). SN74CBT3345C: OE activeHigh, OE-bar activeLow, any, closed at both low.
        ("control: dual-enable bus switch, any, one activeLow enable, SPST-NC", DUAL, [], True),
        ("control: any, both enables activeHigh, SPST-NO", DUAL,
         [(SW_OE_BAR + ["polarity"], "activeHigh"), (SW_CFG, "SPST-NO")], True),
        ("control: all, one activeHigh and one activeLow enable, SPST-NO", DUAL,
         [(SW_COMB, "all"), (SW_CFG, "SPST-NO")], True),
        ("control: all, both enables activeLow, SPST-NC", DUAL,
         [(SW_COMB, "all"), (SW_OE + ["polarity"], "activeLow")], True),
        ("control: dual-enable bus switch without enableCombination (the field is optional; nothing is tied)", DUAL,
         [(SW_COMB, DELETE), (SW_CFG, "SPST-NO")], True),
        ("any with one activeLow enable stored as SPST-NO (closed at both low)", DUAL,
         [(SW_CFG, "SPST-NO")], False),
        ("any with both enables activeHigh stored as SPST-NC (open at both low)", DUAL,
         [(SW_OE_BAR + ["polarity"], "activeHigh")], False),
        ("all with one activeHigh enable stored as SPST-NC (open at both low)", DUAL,
         [(SW_COMB, "all")], False),
        ("all with both enables activeLow stored as SPST-NO (closed at both low)", DUAL,
         [(SW_COMB, "all"), (SW_OE + ["polarity"], "activeLow"), (SW_CFG, "SPST-NO")], False),
        # (stored with SPST-NO, so that only the closed list of values can refuse these three)
        ("enableCombination value outside the list (or)", DUAL, [(SW_COMB, "or"), (SW_CFG, "SPST-NO")], False),
        ("enableCombination in another case (ANY)", DUAL, [(SW_COMB, "ANY"), (SW_CFG, "SPST-NO")], False),
        ("enableCombination as free text", DUAL,
         [(SW_COMB, "OE high or OE-bar low"), (SW_CFG, "SPST-NO")], False),
        ("enableCombination without a pinout", DUAL, [(SW_PINS, DELETE)], False),
        ("enableCombination with a single enable input", DUAL,
         [(SW_OE, {"pin": "1", "name": "NC", "function": "noConnect"})], False),
        ("enableCombination with an enable input that has no polarity", DUAL,
         [(SW_OE + ["polarity"], DELETE)], False),
        ("enableCombination with another control input in the pinout (logicInput)", DUAL,
         [(SW_PINS + [1], {"pin": "2", "name": "SEL", "function": "logicInput"})], False),
        ("enableCombination with a disable input in the pinout", DUAL,
         [(SW_PINS + [1], {"pin": "2", "name": "DIS", "function": "disable", "polarity": "activeHigh"})], False),
        ("enableCombination on switches of both kinds (SPST-NO-NC)", DUAL, [(SW_CFG, "SPST-NO-NC")], False),
        ("enableCombination on a switch that is not single-throw (SPDT)", DUAL, [(SW_CFG, "SPDT")], False),
        ("enableCombination on a part whose control inputs are selects, not enables",
         "tmux1123-mixed-spst-analog-switch.json", [(SW_COMB, "any")], False),
        # a DAC states its architecture or says, with evidence, that the maker's documents name none
        ("control: DAC marked architectureNotStated, with evidence", "ltc7106-current-dac.json",
         [], True),
        ("control: DAC with an architecture and no marker needs no evidence", "ltc7106-current-dac.json",
         [(DAC_EL + ["architectureNotStated"], DELETE), (DAC_EL + ["architecture"], "r2r"), (DAC_DS + ["provenance"], DELETE)], True),
        ("control: DAC evidence spelled datasheetInfo.electrical.architecture", "ltc7106-current-dac.json",
         [(DAC_EV + ["fields"], ["datasheetInfo.electrical.architecture"])], True),
        ("control: DAC evidence explicitly not retracted", "ltc7106-current-dac.json",
         [(DAC_EV + ["retracted"], False)], True),
        ("control: empty DAC seed", "ltc7106-current-dac.json",
         [(["dac"], {})], True),
        ("DAC with neither architecture nor marker", "ltc7106-current-dac.json",
         [(DAC_EL + ["architectureNotStated"], DELETE)], False),
        ("DAC with both architecture and marker", "ltc7106-current-dac.json",
         [(DAC_EL + ["architecture"], "r2r")], False),
        ("DAC architectureNotStated false", "ltc7106-current-dac.json",
         [(DAC_EL + ["architectureNotStated"], False)], False),
        ("DAC architecture outside the enum", "ltc7106-current-dac.json",
         [(DAC_EL + ["architectureNotStated"], DELETE), (DAC_EL + ["architecture"], "notStated")], False),
        ("DAC with the marker but no resolution", "ltc7106-current-dac.json",
         [(DAC_EL + ["resolution"], DELETE)], False),
        ("DAC marker without provenance", "ltc7106-current-dac.json",
         [(DAC_DS + ["provenance"], DELETE)], False),
        ("DAC marker without its evidence entry", "ltc7106-current-dac.json",
         [(DAC_EV, DELETE)], False),
        ("DAC marker, evidence without fields", "ltc7106-current-dac.json",
         [(DAC_EV + ["fields"], DELETE)], False),
        ("DAC marker, evidence without a verification", "ltc7106-current-dac.json",
         [(DAC_EV + ["verification"], DELETE)], False),
        ("DAC marker, evidence notAttempted", "ltc7106-current-dac.json",
         [(DAC_EV + ["verification"], "notAttempted")], False),
        ("DAC marker, evidence from a distributor", "ltc7106-current-dac.json",
         [(DAC_EV + ["source"], "distributor")], False),
        ("DAC marker, evidence retracted", "ltc7106-current-dac.json",
         [(DAC_EV + ["retracted"], True), (DAC_EV + ["retractionReason"], "superseded")], False),
        # analog I/O: an ADC half and a DAC half, each its own family's electrical block; shared blocks have one home
        ("control: unmodified analog I/O example", AIO_FILE, [], True),
        ("control: empty analog I/O seed", AIO_FILE, [(AIO, {})], True),
        ("control: analog I/O as a bare component", AIO_FILE, [(["inputs"], DELETE), (["outputs"], DELETE)], True),
        ("control: analog I/O with every shared block per converter, none at part level (AD5590 layout)",
         AIO_FILE, _aio_per_converter(), True),
        ("control: analog I/O with per-converter references under a part-level interface and supply, 9 inputs and "
         "4 DACs (AD7294 layout)", AIO_FILE,
         [(AIO_EL + ["referenceSource"], DELETE), (AIO_EL + ["referenceVoltage"], DELETE),
          (AIO_ADC + ["referenceSource"], "internal"), (AIO_ADC + ["referenceVoltage"], {"minimum": 2.49, "maximum": 2.51}),
          (AIO_DAC + ["referenceSource"], "internal"),
          (AIO_DAC + ["referenceVoltage"], {"minimum": 2.49, "nominal": 2.5, "maximum": 2.51}),
          (AIO_ADC + ["numberOfChannels"], 9), (AIO_DAC + ["numberOfChannels"], 4),
          (AIO_EL + ["digitalInterface"], ["I2C"])], True),
        ("analog I/O without the ADC half", AIO_FILE, [(AIO_ADC, DELETE)], False),
        ("analog I/O without the DAC half", AIO_FILE, [(AIO_DAC, DELETE)], False),
        ("analog I/O ADC half without an architecture", AIO_FILE, [(AIO_ADC + ["architecture"], DELETE)], False),
        ("analog I/O ADC half without a resolution", AIO_FILE, [(AIO_ADC + ["resolution"], DELETE)], False),
        ("analog I/O ADC architecture outside the adc list", AIO_FILE, [(AIO_ADC + ["architecture"], "sar")], False),
        ("analog I/O DAC half without a resolution", AIO_FILE, [(AIO_DAC + ["resolution"], DELETE)], False),
        ("analog I/O DAC half without an architecture", AIO_FILE, [(AIO_DAC + ["architecture"], DELETE)], False),
        ("analog I/O DAC half with architectureNotStated in place of an architecture", AIO_FILE,
         [(AIO_DAC + ["architecture"], DELETE), (AIO_DAC + ["architectureNotStated"], True)], False),
        ("analog I/O DAC half with both architecture and marker", AIO_FILE,
         [(AIO_DAC + ["architectureNotStated"], True)], False),
        ("analog I/O DAC architecture outside the dac list", AIO_FILE, [(AIO_DAC + ["architecture"], "SAR")], False),
        ("unknown key in the analog I/O ADC half", AIO_FILE, [(AIO_ADC + ["unknownKey"], 1)], False),
        ("unknown key in the analog I/O DAC half", AIO_FILE, [(AIO_DAC + ["unknownKey"], 1)], False),
        ("unknown key in the analog I/O part-level electricals", AIO_FILE, [(AIO_EL + ["unknownKey"], 1)], False),
        ("DAC-only key (settlingTime) at analog I/O part level", AIO_FILE, [(AIO_EL + ["settlingTime"], 2e-6)], False),
        ("ADC-only key (sampleRate) in the analog I/O DAC half", AIO_FILE, [(AIO_DAC + ["sampleRate"], 400000)], False),
        ("DAC-only key (guaranteedMonotonic) in the analog I/O ADC half", AIO_FILE,
         [(AIO_ADC + ["guaranteedMonotonic"], True)], False),
        ("analog I/O part-level referenceVoltage as a bare number", AIO_FILE,
         [(AIO_EL + ["referenceVoltage"], 1.25)], False),
        ("analog I/O document that also carries an adc family", AIO_FILE, [(["adc"], {})], False),
        ("designRequirements deviceType analogIo (not the family name)", AIO_FILE,
         [(["inputs", "designRequirements", "deviceType"], "analogIo")], False),
    ] + _aio_one_home() + _conditions_and_translator_cases() + _package_supply_current_cases()


LG_EL = ["logicGate", "manufacturerInfo", "datasheetInfo", "electrical"]
FSA = "fsa2567-4pdt-analog-switch.json"
FXL = "fxl4td245-dual-supply-translator.json"
DEC = "74vhc139-dual-decoder.json"
UNB = "nc7szu04-unbuffered-inverter.json"
SCHMITT = "sn74lvc1g17-schmitt-buffer.json"
HOLD = "74lvth16373-bus-hold-latch.json"
KA324 = "ka324-quad-opamp-package-supply-current.json"
NE5532 = "ne5532-dual-opamp-package-supply-current.json"
KA393 = "ka393-dual-comparator-package-supply-current.json"


def _conditions_and_translator_cases():
    """Switch condition rows, 4PDT, dual-supply level shifters, the decoder function value, the unbuffered
    flag and the bus-hold flag: positive controls first, then one rejection per rule."""
    iso = SW_EL + ["offIsolationPoints", 0]
    xt = SW_EL + ["crosstalkPoints", 0]
    lk = SW_EL + ["offLeakageCurrentPoints", 0]
    bw = SW_EL + ["bandwidthPoints", 0]
    ron = SW_EL + ["onResistancePoints"]
    thr0 = LG_EL + ["inputThresholds", 0]
    lev0 = LG_EL + ["outputLevels", 0]
    pd0 = LG_EL + ["propagationDelays", 0]
    good_ron = {"resistance": {"nominal": 7.0, "maximum": 12.0}, "supplyVoltage": {"nominal": 1.8}}
    return [
        ("control: unmodified 4PDT switch example with condition rows", FSA, [], True),
        ("control: unmodified dual-supply translator example", FXL, [], True),
        ("control: unmodified decoder example", DEC, [], True),
        ("control: unmodified unbuffered inverter example", UNB, [], True),
        ("control: on-resistance row with a supply voltage", FSA, [(ron, [good_ron])], True),
        ("control: on-resistance row on bipolar supplies", FSA,
         [(ron, [{"resistance": {"maximum": 2.4}, "supplyVoltage": {"nominal": 30}, "dualSupply": True}])], True),
        ("control: unbuffered false on a Schmitt buffer", SCHMITT, [(LG_EL + ["unbuffered"], False)], True),
        ("control: unmodified bus-hold latch example", HOLD, [], True),
        ("control: busHold false (the version without bus-hold)", HOLD, [(LG_EL + ["busHold"], False)], True),
        ("control: busHold true on a dual-supply translator", FXL, [(LG_EL + ["busHold"], True)], True),
        # --- analog switch: 4PDT and the condition rows
        ("switch configuration 4PDT in another case (4pdt)", FSA, [(SW_CFG, "4pdt")], False),
        ("switch configuration with a count in it (SPDT x4)", FSA, [(SW_CFG, "SPDT x4")], False),
        ("off-isolation row without its frequency", FSA, [(iso + ["frequency"], DELETE)], False),
        ("off-isolation row with the frequency as text", FSA, [(iso + ["frequency"], "10 MHz")], False),
        ("off-isolation row with a free-text conditions key", FSA, [(iso + ["conditions"], "RL = 50 Ohm")], False),
        ("off-isolation row with a bare number instead of a band", FSA, [(iso + ["isolation"], -60)], False),
        ("off-isolation row whose supply voltage is a bare number", FSA, [(iso + ["supplyVoltage"], 3.3)], False),
        ("crosstalk row without its frequency", FSA, [(xt + ["frequency"], DELETE)], False),
        ("crosstalk row with a zero frequency", FSA, [(xt + ["frequency"], 0)], False),
        ("crosstalk row with an unknown key (notes)", FSA, [(xt + ["notes"], "non-adjacent")], False),
        ("leakage row with a bare number instead of a band", FSA, [(lk + ["current"], 6e-8)], False),
        ("leakage row with dualSupply but no supply voltage", FSA,
         [(lk + ["supplyVoltage"], DELETE), (lk + ["dualSupply"], False)], False),
        ("leakage row with dualSupply as text", FSA, [(lk + ["dualSupply"], "yes")], False),
        ("leakage row with the temperature as a bare number", FSA, [(lk + ["temperatureRange"], 25)], False),
        ("bandwidth row with no condition at all", FSA, [(bw + ["supplyVoltage"], DELETE)], False),
        ("bandwidth row with a bare number instead of a band", FSA, [(bw + ["bandwidth"], 4.75e8)], False),
        ("bandwidth rows as an empty list", FSA, [(SW_EL + ["bandwidthPoints"], [])], False),
        ("on-resistance row with no condition at all", FSA, [(ron, [{"resistance": {"maximum": 12.0}}])], False),
        ("on-resistance row with a bare number instead of a band", FSA,
         [(ron, [dict(good_ron, resistance=12.0)])], False),
        ("on-resistance row with an unknown key (testCurrent)", FSA,
         [(ron, [dict(good_ron, testCurrent=0.02)])], False),
        ("on-resistance rows as one object instead of a list", FSA, [(ron, good_ron)], False),
        # --- logic: dual-supply level shifters
        ("dual-supply part that also states supplyVoltage", FXL,
         [(LG_EL + ["supplyVoltage"], {"minimum": 1.1, "maximum": 3.6})], False),
        ("dual-supply part without directionControl", FXL, [(LG_EL + ["directionControl"], DELETE)], False),
        ("side-A supply without a side-B supply", FXL, [(LG_EL + ["supplyVoltageB"], DELETE)], False),
        ("part with neither supplyVoltage nor the two sides", FXL,
         [(LG_EL + ["supplyVoltageA"], DELETE), (LG_EL + ["supplyVoltageB"], DELETE)], False),
        ("two supply rails on a function that is not levelShifter", FXL, [(LG_EL + ["function"], "buffer")], False),
        ("side-A supply as a bare number", FXL, [(LG_EL + ["supplyVoltageA"], 3.3)], False),
        ("directionControl with an unknown value (bidirectional)", FXL,
         [(LG_EL + ["directionControl"], "bidirectional")], False),
        ("supplyRelation with an unknown value (aBelowB)", FXL, [(LG_EL + ["supplyRelation"], "aBelowB")], False),
        ("controlInputSupply with a pin name (VCCA)", FXL, [(LG_EL + ["controlInputSupply"], "VCCA")], False),
        ("dual-supply threshold row keyed by supplyVoltage", FXL,
         [(thr0 + ["supplyVoltageA"], DELETE), (thr0 + ["supplyVoltage"], 2.7)], False),
        ("dual-supply threshold row without a port", FXL, [(thr0 + ["port"], DELETE)], False),
        ("threshold row with an unknown port (C)", FXL, [(thr0 + ["port"], "C")], False),
        ("threshold row for port A keyed by the side-B supply only", FXL,
         [(thr0 + ["supplyVoltageA"], DELETE), (thr0 + ["supplyVoltageB"], 2.7)], False),
        ("output-level row for the control port", FXL, [(lev0 + ["port"], "control")], False),
        ("output-level row with the side-A supply as text", FXL, [(lev0 + ["supplyVoltageA"], "2.7 V")], False),
        ("dual-supply delay row without a direction", FXL, [(pd0 + ["direction"], DELETE)], False),
        ("dual-supply delay row with the direction as printed text (A to B)", FXL,
         [(pd0 + ["direction"], "A to B")], False),
        ("dual-supply delay row with one supply only", FXL, [(pd0 + ["supplyVoltageB"], DELETE)], False),
        ("single-supply part with a row keyed by side A", DEC,
         [(LG_EL + ["inputThresholds", 0, "supplyVoltage"], DELETE),
          (LG_EL + ["inputThresholds", 0, "supplyVoltageA"], 2.0), (LG_EL + ["inputThresholds", 0, "port"], "A")],
         False),
        ("single-supply part with a port on a row", DEC, [(LG_EL + ["inputThresholds", 0, "port"], "A")], False),
        ("single-supply part with directionControl", DEC, [(LG_EL + ["directionControl"], "fixed")], False),
        ("single-supply delay row with a direction", DEC,
         [(LG_EL + ["propagationDelays", 0, "direction"], "aToB")], False),
        # --- logic: thresholds as a fraction of the supply
        ("threshold ratio written as a percentage (70)", DEC,
         [(LG_EL + ["inputThresholds", 1, "inputHighRatio"], 70)], False),
        ("threshold row with V_IH both in volts and as a ratio", DEC,
         [(LG_EL + ["inputThresholds", 1, "inputHigh"], 2.1)], False),
        ("threshold ratio on a Schmitt-trigger input", SCHMITT,
         [(LG_EL + ["inputThresholds", 0, "inputHighRatio"], 0.7)], False),
        # --- logic: function values, decoder outputs, unbuffered
        ("function with an unknown value (demultiplexer)", DEC, [(LG_EL + ["function"], "demultiplexer")], False),
        ("decoder without outputsPerGate", DEC, [(LG_EL + ["outputsPerGate"], DELETE)], False),
        ("outputsPerGate as text", DEC, [(LG_EL + ["outputsPerGate"], "4")], False),
        ("outputsPerGate of one", DEC, [(LG_EL + ["outputsPerGate"], 1)], False),
        ("outputsPerGate on an inverter", UNB, [(LG_EL + ["outputsPerGate"], 2)], False),
        ("unbuffered as text", UNB, [(LG_EL + ["unbuffered"], "yes")], False),
        ("unbuffered true on a buffer", UNB, [(LG_EL + ["function"], "buffer")], False),
        ("unbuffered true on a Schmitt-trigger input", SCHMITT,
         [(LG_EL + ["function"], "inverter"), (LG_EL + ["unbuffered"], True)], False),
        # the two values taken out of the draft: no sheet on disk prints them, they return with the first sheet read
        ("function multiplexer (not a value: no sheet read yet)", DEC,
         [(LG_EL + ["function"], "multiplexer"), (LG_EL + ["outputsPerGate"], DELETE)], False),
        ("function configurableGate (not a value: no sheet read yet)", DEC,
         [(LG_EL + ["function"], "configurableGate"), (LG_EL + ["outputsPerGate"], DELETE)], False),
        # --- logic: bus-hold
        ("busHold as text", HOLD, [(LG_EL + ["busHold"], "yes")], False),
        ("busHold as a number", HOLD, [(LG_EL + ["busHold"], 1)], False),
        ("busHold as the hold current", HOLD, [(LG_EL + ["busHold"], 7.5e-05)], False),
        ("bus-hold flag under another spelling (bushold)", HOLD,
         [(LG_EL + ["busHold"], DELETE), (LG_EL + ["bushold"], True)], False),
        ("unknown key in logic electricals (dataRate)", FXL, [(LG_EL + ["dataRate"], 1.4e8)], False),
    ]


def _package_supply_current_cases():
    """Whole-package supply current of multi-channel amplifiers and comparators (supplyCurrent, a band, and
    supplyCurrentPoints, typed rows): positive controls first, then one rejection per rule."""
    band = {"nominal": 0.008, "maximum": 0.016}
    row = {"current": {"nominal": 0.0007, "maximum": 0.0012}, "supplyVoltage": {"nominal": 5}}
    opa, cmp_ = OPA_EL, CMP_EL
    pts = opa + ["supplyCurrentPoints"]
    cpts = cmp_ + ["supplyCurrentPoints"]
    per_channel = ["supply", "quiescentCurrentPerChannel"]
    pga_dual = [(PGA_EL + ["numberOfChannels"], 2), (PGA_EL + ["supplyCurrent"], {"nominal": 0.03})]
    return [
        ("control: unmodified quad op amp with package supply-current rows (KA324)", KA324, [], True),
        ("control: unmodified dual op amp with one package supply current (NE5532)", NE5532, [], True),
        ("control: unmodified dual comparator with package supply-current rows (KA393)", KA393, [], True),
        ("control: op amp with the headline band beside its rows", KA324,
         [(opa + ["supplyCurrent"], {"nominal": 0.0007, "maximum": 0.0012})], True),
        ("control: op amp row on bipolar supplies over temperature", NE5532,
         [(pts, [{"current": {"maximum": 0.013}, "supplyVoltage": {"nominal": 30}, "dualSupply": True,
                  "temperatureRange": {"minimum": -55, "maximum": 125}}])], True),
        ("control: comparator with one package supply current", KA393,
         [(cpts, DELETE), (cmp_ + ["supplyCurrent"], {"nominal": 0.0008, "maximum": 0.0025})], True),
        ("control: two-channel programmable-gain amplifier with a package supply current", "lmh6504-variable-gain-amplifier.json",
         pga_dual, True),
        ("control: multi-channel op amp with the per-channel figure and no package figure", KA324,
         [(pts, DELETE), (opa + per_channel, 0.0002)], True),
        # --- op amp (amplifierCommon)
        ("op amp package supply current as a bare number", NE5532, [(opa + ["supplyCurrent"], 0.008)], False),
        ("op amp package supply current as text", NE5532, [(opa + ["supplyCurrent"], "8 mA")], False),
        ("op amp package supply current with an unknown bound (typical)", NE5532,
         [(opa + ["supplyCurrent"], {"typical": 0.008})], False),
        ("op amp with a package supply current and a per-channel figure", NE5532,
         [(opa + per_channel, 0.004)], False),
        ("op amp with package supply-current rows and a per-channel figure", KA324,
         [(opa + per_channel, 0.000175)], False),
        ("package supply current on a single-channel op amp", NE5532, [(opa + ["numberOfChannels"], 1)], False),
        ("package supply current without numberOfChannels", NE5532, [(opa + ["numberOfChannels"], DELETE)], False),
        ("package supply-current rows on a single-channel op amp", KA324, [(opa + ["numberOfChannels"], 1)], False),
        ("package supply current inside the supply block", NE5532,
         [(opa + ["supplyCurrent"], DELETE), (opa + ["supply", "supplyCurrent"], band)], False),
        ("package supply current under another name (totalSupplyCurrent)", NE5532,
         [(opa + ["supplyCurrent"], DELETE), (opa + ["totalSupplyCurrent"], band)], False),
        ("supply-current row with no condition at all", KA324, [(pts, [{"current": {"maximum": 0.003}}])], False),
        ("supply-current row with a bare number instead of a band", KA324, [(pts, [dict(row, current=0.0007)])], False),
        ("supply-current row without its current", KA324, [(pts, [{"supplyVoltage": {"nominal": 5}}])], False),
        ("supply-current row whose supply voltage is a bare number", KA324,
         [(pts, [dict(row, supplyVoltage=5)])], False),
        ("supply-current row with a free-text conditions key", KA324,
         [(pts, [dict(row, conditions="RL = inf")])], False),
        ("supply-current row with an unknown key (loadResistance)", KA324,
         [(pts, [dict(row, loadResistance=2000)])], False),
        ("supply-current row with dualSupply but no supply voltage", KA324,
         [(pts, [{"current": {"maximum": 0.003}, "dualSupply": True, "temperatureRange": {"nominal": 25}}])], False),
        ("supply-current rows as an empty list", KA324, [(pts, [])], False),
        ("supply-current rows as one object instead of a list", KA324, [(pts, row)], False),
        # --- comparator
        ("comparator package supply current as a bare number", KA393,
         [(cpts, DELETE), (cmp_ + ["supplyCurrent"], 0.0008)], False),
        ("comparator with package supply-current rows and a per-channel figure", KA393,
         [(cmp_ + per_channel, 0.0003)], False),
        ("package supply-current rows on a single-channel comparator", KA393, [(cmp_ + ["numberOfChannels"], 1)], False),
        ("comparator package supply-current rows without numberOfChannels", KA393,
         [(cmp_ + ["numberOfChannels"], DELETE)], False),
        ("comparator supply-current row with no condition at all", KA393,
         [(cpts, [{"current": {"maximum": 0.0025}}])], False),
        ("comparator supply-current row with an unknown key (notes)", KA393,
         [(cpts, [dict(row, notes="RL = inf")])], False),
        ("package supply current on a single-channel comparator", "tlv3201-comparator.json",
         [(cmp_ + per_channel, DELETE), (cmp_ + ["supplyCurrent"], {"nominal": 4e-05})], False),
        # --- the other families built on amplifierCommon follow the same rules; families without the slot refuse it
        ("single-channel programmable-gain amplifier with a package supply current", "lmh6504-variable-gain-amplifier.json",
         [(PGA_EL + ["supplyCurrent"], {"nominal": 0.03})], False),
        ("two-channel programmable-gain amplifier with a package and a per-channel figure", "lmh6504-variable-gain-amplifier.json",
         pga_dual + [(PGA_EL + per_channel, 0.015)], False),
        ("package supply current on an ADC (no such slot in that family)", "ads1115-adc.json",
         [(ADC_EL + per_channel, DELETE), (ADC_EL + ["supplyCurrent"], {"nominal": 0.0006})], False),
    ]


def main():
    registry = load_all()
    errors = 0

    # 1. meta-validate + resolve every $ref
    for f in sorted(glob.glob(os.path.join(HERE, "schemas", "**", "*.json"), recursive=True)):
        doc = json.load(open(f))
        rel = os.path.relpath(f, HERE)
        try:
            Draft202012Validator.check_schema(doc)
        except Exception as exc:
            errors += 1
            print(f"\nMETA-SCHEMA FAIL {rel}: {exc}")
            continue
        base = doc.get("$id")
        resolver = registry.resolver(base_uri=base or "")
        bad = []
        for ref in set(iter_refs(doc)):
            try:
                resolver.lookup(ref)
            except Unresolvable as exc:
                bad.append((ref, str(exc)))
        if bad:
            errors += len(bad)
            print(f"\nUNRESOLVED $ref in {rel}:")
            for ref, msg in bad:
                print(f"    {ref}")
        else:
            print(f"  schema OK: {rel}")

    # 2. examples validate against AAS.json
    aas = registry.get_or_retrieve("https://psma.com/aas/AAS.json").value.contents
    validator = Draft202012Validator(aas, registry=registry)
    for f in sorted(glob.glob(os.path.join(HERE, "examples", "*.json"))):
        inst = json.load(open(f))
        errs = sorted(validator.iter_errors(inst), key=lambda e: list(e.path))
        if errs:
            errors += len(errs)
            print(f"\nFAIL {os.path.basename(f)}:")
            for e in errs[:20]:
                print("   ", list(e.path), "->", e.message)
        else:
            print(f"  example OK: {os.path.basename(f)}")

    # 3. citizenship — each example, wrapped under the PEAS 'analog' branch, is a
    #    valid PEAS document. AAS uses the SAS pattern (family name at the top
    #    level), so the component nests under 'analog' in a PEAS document
    #    ({inputs, analog: <bare AAS component>, outputs}), exactly as a
    #    semiconductor nests under 'semiconductor'. This gate passes only once
    #    PEAS/peas.json carries the 'analog' branch + designRequirements if/then.
    try:
        peas = registry.get_or_retrieve("https://psma.com/peas/peas.json").value.contents
        peas_validator = Draft202012Validator(peas, registry=registry)
        for f in sorted(glob.glob(os.path.join(HERE, "examples", "*.json"))):
            inst = json.load(open(f))
            component = {k: v for k, v in inst.items() if k not in ("inputs", "outputs")}
            wrapped = {"analog": component}
            if "inputs" in inst:
                wrapped["inputs"] = inst["inputs"]
            if "outputs" in inst:
                wrapped["outputs"] = inst["outputs"]
            errs = sorted(peas_validator.iter_errors(wrapped), key=lambda e: list(e.path))
            if errs:
                errors += len(errs)
                print(f"\nCITIZENSHIP FAIL {os.path.basename(f)} (PEAS needs the 'analog' branch):")
                for e in errs[:20]:
                    print("   ", list(e.path), "->", e.message)
            else:
                print(f"  citizenship OK (valid PEAS under 'analog'): {os.path.basename(f)}")
    except Exception as exc:
        errors += 1
        print(f"\nFAIL: citizenship gate cannot run (PEAS not resolvable): {exc}")

    # 4. negative cases — mutations that MUST be rejected, plus positive controls
    ran = 0
    for label, fname, muts, must_be_valid in negative_cases():
        doc = json.load(open(os.path.join(HERE, "examples", fname)))
        for path, value in muts:
            doc = _mutate(doc, path, value)
        valid = not any(True for _ in validator.iter_errors(doc))
        ran += 1
        if valid != must_be_valid:
            errors += 1
            print(f"\nNEGATIVE-GATE FAIL ({'expected valid' if must_be_valid else 'expected REJECTED'}): {label}")
        else:
            print(f"  {'control OK' if must_be_valid else 'rejected OK'}: {label}")
    if ran == 0:
        errors += 1
        print("\nFAIL: negative gate ran 0 cases")

    print("\n" + ("PASS" if errors == 0 else f"FAIL ({errors} errors)"))
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
