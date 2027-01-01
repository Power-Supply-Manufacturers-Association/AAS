# AAS — Analog Agnostic Structure

> A vendor- and simulator-neutral description of a **generic analog / linear IC** — the op amps, comparators, data converters and analog switches that sit between the power stage and the controller.

AAS is a [JSON Schema 2020-12](https://json-schema.org/draft/2020-12/schema) data model for one **analog IC**. It is a sibling of MAS (magnetics), CAS (capacitors), SAS (semiconductors), RAS (resistors), CTAS (control ICs) and CONAS (connectors) under the **PEAS** umbrella. Every valid AAS document is also a valid [PEAS](https://github.com/Power-Supply-Manufacturers-Association/PEAS) document — the `analog` branch.

## What belongs here

AAS is the home for **domain-agnostic analog building blocks**:

| Family (top-level discriminator) | Examples |
| --- | --- |
| `operationalAmplifier` | OPA192, TLV9061, ADA4522; THS3201 (current feedback), THS4501 (fully differential); KA324, NE5532 (whole-package supply current) |
| `comparator` | LM393, TLV3201, LT1716; KA393 (whole-package supply current) |
| `instrumentationAmplifier` | AD620, INA128, AD8421 |
| `differenceAmplifier` | INA117, AD8276, AD8475 |
| `programmableGainAmplifier` | PGA280, MCP6S26, AD8253; LMH6504 (continuous VGA) |
| `buffer` | BUF634, LMH6321 (line driver), AD8075 (video) |
| `sampleHold` | LF398, AD783, AD9101 |
| `analogSwitch` | ADG1419, TS5A23159, DG419; TMUX1123 (normally-open and normally-closed channels in one package); SN74CBT3345C (two enable inputs of opposite polarity, either one closes the switches); FSA2567 (4PDT under one select input, isolation and crosstalk rows with their frequency) |
| `multiplexer` | ADG706, CD74HC4051, MAX4051 |
| `adc` | ADS1115, AD7124, ADS8688, AD9226; AD678 (subranging) |
| `dac` | AD5681, DAC8568, MCP4725, AD9744 |
| `analogInputOutput` | AD7569 / AD7669 (analog I/O system), AD5590 (analog I/O port), AD7294 (monitor and control): an ADC and DACs in one package |
| `digitalPotentiometer` | AD5160, MCP41xx, TPL0401, DS1809 |
| `digitalIsolator` | ISO7741, ADuM1401, Si8641, ISOW7741 (isoPower), ISO1042 (isolated CAN) |
| `logicGate` | SN74LVC1G17 (Schmitt buffer), SN74AHC1G04, 74HC00, SN74LVC1T45 (level shifter); FXL4TD245 (dual-supply translator, both rails in one levelShifting block); 74VHC139 (decoder); NC7SZU04 (unbuffered inverter); 74LVTH16373 (bus-hold latch) |
| `currentSensor` | ACS724, TMCS1100, MLX91220, LEM LA 55-P (closed-loop transducer) |

Isolated amplifiers and isolated delta-sigma modulators / ADCs (AMC1301, AMC1306, AD7403, ADuM7701) are `differenceAmplifier` / `adc` carrying `electrical.isolation`, the shared PEAS `isolationRating` block that digital isolators, current sensors and CTAS isolated controllers also use.

## What does NOT belong here

- **Power-control ICs** (PWM / LLC / PFC / phase-shift / sync-rectifier controllers, gate drivers incl. isolated ones, non-isolated shunt current-sense amplifiers, voltage references, shunt regulators, hot-swap / eFuse) → **CTAS**.
- **Passive current transformers and Rogowski coils** → **MAS**. **Optocouplers** are not catalogued yet (a later family will reuse PEAS `isolationRating`). Magnetic **field** sensors (output per tesla) are out of scope.
- **Discrete power semiconductors** (MOSFET / diode / IGBT / BJT) → **SAS**.

The boundary test: if the part's reason-for-being is *controlling or sensing a power converter*, it is CTAS. A generic op amp / comparator / ADC that shows up equally in audio, instrumentation and sensor front-ends is AAS.

## Shape

```
AAS document
  inputs       designRequirements seed (+ optional operatingPoints)
  <family>     exactly one of the 19 families (the table above plus the ideal behavioural blocks `multiplier`, `summer`, `integrator`) (the field name is the discriminator)
  outputs[]    per-operating-point results (powerDissipation, thermal, selection)
```

The family is discriminated by **which top-level field is present** (the SAS pattern), because the families have disjoint parameter sets. Identification (`part` / `thermal` / `mechanical`) and the recurring electrical cores (`supply`, `amplifierCommon`, `switchCore`, `converterDynamics`) live in `schemas/utils.json`; family-specific electricals live in the per-family files.

## Validate

```bash
pip install jsonschema referencing
python3 scripts/validate.py
```

Requires the sibling repos (at least PEAS) checked out alongside AAS in the `PSMA/` layout, because cross-repo `$ref`s resolve by absolute `https://psma.com/...` `$id`.

See `docs/schema.md` for the field-by-field reference and `examples/` for worked documents.
