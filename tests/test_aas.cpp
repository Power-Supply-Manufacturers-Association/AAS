// Catch2 tests for aas_to_cias — the AAS analog-block -> CIAS leaf lowering.
#include <catch2/catch_test_macros.hpp>
#include <catch2/matchers/catch_matchers_string.hpp>
#include <nlohmann/json.hpp>
#include "AasConverter.hpp"

using json = nlohmann::json;
using Catch::Matchers::ContainsSubstring;

namespace {
json comparator_doc(bool with_behavioral) {
    json cmp = json::object();
    if (with_behavioral)
        cmp["behavioral"] = {{"outputHigh", 5.0}, {"outputLow", 0.0}, {"hysteresis", 0.01}};
    else
        cmp["manufacturerInfo"] = {{"name", "TI"}};
    return {{"analog", {{"comparator", cmp}}},
            {"inputs", {{"designRequirements", json::object()}}}};
}
} // namespace

TEST_CASE("comparator with behavioral lowers to a one-atom leaf", "[aas]") {
    const json leaf = AAS::aas_to_cias(comparator_doc(true), PEAS::Fidelity(PEAS::Fidelity::Origin::REQUIREMENTS), "U1");
    CHECK(leaf.at("name") == "U1");
    CHECK(leaf.at("ports").size() == 3);        // inPlus / inMinus / out
    CHECK(leaf.at("components").size() == 1);
    const json& atom = leaf.at("components")[0].at("data");
    CHECK(atom.at("analog").at("comparator").at("behavioral").at("outputHigh") == 5.0);
    // every pin is exposed as a like-named port net
    CHECK(leaf.at("connections").size() == 3);
}

TEST_CASE("datasheet-only comparator (no behavioral) throws — H11a regression", "[aas]") {
    CHECK_THROWS_WITH(AAS::aas_to_cias(comparator_doc(false), PEAS::Fidelity(PEAS::Fidelity::Origin::REQUIREMENTS), "U1"),
                      ContainsSubstring("no behavioral block"));
}

TEST_CASE("bare AAS payload (no PEAS 'analog' wrapper) also lowers", "[aas]") {
    json bare = {{"comparator", {{"behavioral", {{"outputHigh", 3.3}, {"outputLow", 0.0}}}}}};
    const json leaf = AAS::aas_to_cias(bare, PEAS::Fidelity(PEAS::Fidelity::Origin::REQUIREMENTS), "U2");
    CHECK(leaf.at("components")[0].at("data").at("analog").at("comparator")
              .at("behavioral").at("outputHigh") == 3.3);
}

TEST_CASE("unsupported analog block throws", "[aas]") {
    json doc = {{"analog", {{"operationalAmplifier", json::object()}}}};
    CHECK_THROWS_WITH(AAS::aas_to_cias(doc, PEAS::Fidelity(PEAS::Fidelity::Origin::REQUIREMENTS), "U3"),
                      ContainsSubstring("no supported block"));
}

TEST_CASE("integrator behavioral block is carried verbatim", "[aas]") {
    json doc = {{"analog", {{"integrator", {{"behavioral",
                   {{"gain", 1000.0}, {"outputLow", 0.0}, {"outputHigh", 2.5}}}}}}}};
    const json leaf = AAS::aas_to_cias(doc, PEAS::Fidelity(PEAS::Fidelity::Origin::REQUIREMENTS), "G1");
    CHECK(leaf.at("ports").size() == 2);        // in / out
    CHECK(leaf.at("components")[0].at("data").at("analog").at("integrator")
              .at("behavioral").at("gain") == 1000.0);
}

TEST_CASE("digital potentiometer is not lowered yet and throws, never falls back", "[aas]") {
    // A digipot has no behavioural lowering (a design-time two-resistor divider is a separate task);
    // until one exists the converter must refuse it loudly rather than emit anything.
    json doc = {{"analog", {{"digitalPotentiometer", {{"manufacturerInfo", {{"name", "Analog Devices"}}}}}}}};
    CHECK_THROWS_WITH(AAS::aas_to_cias(doc, PEAS::Fidelity(PEAS::Fidelity::Origin::REQUIREMENTS), "U4"),
                      ContainsSubstring("no supported block"));
}

TEST_CASE("digital isolator is not lowered and throws, never falls back", "[aas]") {
    // A digital isolator has no behavioural lowering; the converter must refuse it loudly.
    json doc = {{"analog", {{"digitalIsolator", {{"manufacturerInfo", {{"name", "Texas Instruments"}}}}}}}};
    CHECK_THROWS_WITH(AAS::aas_to_cias(doc, PEAS::Fidelity(PEAS::Fidelity::Origin::REQUIREMENTS), "U5"),
                      ContainsSubstring("no supported block"));
}

TEST_CASE("current sensor is not lowered and throws, never falls back", "[aas]") {
    // A current sensor has no behavioural lowering; the converter must refuse it loudly.
    json doc = {{"analog", {{"currentSensor", {{"manufacturerInfo", {{"name", "Allegro MicroSystems"}}}}}}}};
    CHECK_THROWS_WITH(AAS::aas_to_cias(doc, PEAS::Fidelity(PEAS::Fidelity::Origin::REQUIREMENTS), "U6"),
                      ContainsSubstring("no supported block"));
}

// Alf ruling 256: a refusal is typed. An operational amplifier (TIDA-010075's U3, a TLV9001) has no lowering, and
// the converter said so with a plain std::runtime_error, which a caller can only read by its text: Kirchhoff's
// assembler let it through as a crash instead of a typed refusal. The reason enum and the analog function it met
// are what a caller decides on.
TEST_CASE("an analog function without a lowering is a typed AasConversionError", "[aas][typed]") {
    const PEAS::Fidelity f(PEAS::Fidelity::Origin::REQUIREMENTS);
    const json opamp = {{"analog", {{"operationalAmplifier",
                            {{"manufacturerInfo", {{"name", "Texas Instruments"}, {"reference", "TLV9001"}}}}}}},
                        {"inputs", {{"designRequirements", json::object()}}}};
    try {
        (void)AAS::aas_to_cias(opamp, f, "U3");
        FAIL("an operational amplifier was lowered");
    } catch (const AAS::AasConversionError& e) {
        CHECK(e.reason() == AAS::AasConversionReason::UnsupportedAnalogFunction);
        CHECK(e.kinds() == std::vector<std::string>{"operationalAmplifier"});
        CHECK(std::string(e.what()).size() > 0);
    }

    // A supported function without its behavioral block, and a document with no function at all.
    try {
        (void)AAS::aas_to_cias(comparator_doc(false), f, "U1");
        FAIL("a datasheet-only comparator was lowered");
    } catch (const AAS::AasConversionError& e) {
        CHECK(e.reason() == AAS::AasConversionReason::MissingBehavioralModel);
        CHECK(e.kinds() == std::vector<std::string>{"comparator"});
    }
    try {
        (void)AAS::aas_to_cias(json{{"analog", json::object()}}, f, "U7");
        FAIL("an empty analog seed was lowered");
    } catch (const AAS::AasConversionError& e) {
        CHECK(e.reason() == AAS::AasConversionReason::NoAnalogFunction);
        CHECK(e.kinds().empty());
    }
}
