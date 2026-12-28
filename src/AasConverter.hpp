#pragma once

// AasConverter — "generate a CIAS element (leaf) from an AAS analog component".
//
// aas_to_cias(peas, fidelity) returns a small CIAS brick (a "leaf") realising ONE analog block as
// ideal-atom PEAS components wired together — mirroring ras_to_cias / cas_to_cias / sas_to_cias for the
// AAS (analog) family. Supported so far: the comparator, as an ideal behavioural model carried in
// `comparator.behavioral` (outputHigh / outputLow / threshold / hysteresis). The leaf's single atom
// keeps the `analog.comparator.behavioral` block verbatim so the CIAS->simulator converter realises it
// (ngspice: a controlled switch with native Vt/Vh hysteresis).
//
// Input `peas` is a PEAS/AAS analog document — either {"analog": {"comparator": {...}}, ...} or the bare
// {"comparator": {...}}. Output is a CIAS leaf as JSON ({name, ports, components, connections}); it is
// consumed by the CIAS converter, never persisted, so it need not validate against CIAS.json.
//
// Convention: a comparator's pins are "inPlus", "inMinus", "out".
//
// A document that cannot be lowered throws AasConversionError with a reason enum (Alf ruling 256): callers decide
// on reason(), never on the message text.

#include <nlohmann/json.hpp>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>
#include "Fidelity.hpp"

namespace AAS {

// Why an analog document could not be lowered. Callers branch on this, never on the message text.
enum class AasConversionReason {
    UnsupportedAnalogFunction,  // the document's analog function has no lowering (operationalAmplifier, adc, buffer,
                                // ...): only comparator / multiplier / summer / integrator do; kinds() names it
    MissingBehavioralModel,     // a supported function carries no behavioral block (a datasheet-only part);
                                // kinds() names the function
    NoAnalogFunction            // the document names no analog function at all (an empty seed); kinds() is empty
};

class AasConversionError : public std::runtime_error {
public:
    AasConversionError(AasConversionReason reason, std::vector<std::string> kinds, const std::string& message)
        : std::runtime_error(message), reason_(reason), kinds_(std::move(kinds)) {}
    AasConversionReason reason() const noexcept { return reason_; }
    // The analog function(s) the document carries, by their AAS field name (e.g. "operationalAmplifier").
    const std::vector<std::string>& kinds() const noexcept { return kinds_; }

private:
    AasConversionReason reason_;
    std::vector<std::string> kinds_;
};

// peas: a PEAS/AAS analog document. Returns a CIAS leaf brick as JSON. Throws AasConversionError.
nlohmann::json aas_to_cias(const nlohmann::json& peas,
                           const PEAS::Fidelity& fidelity,
                           const std::string& name = "analog");

} // namespace AAS
