"""Uniformly sampled editable slice controls, in normalized shot time."""
import math


def parse(raw):
    keys = {"lower", "upper", "tint_low", "tint_high", "bias", "texture_gain",
            *(f"strength{i}" for i in range(4))}
    if not isinstance(raw, dict) or set(raw) - keys:
        raise ValueError("invalid animated slice control")
    result = {}
    for key, values in raw.items():
        if not isinstance(values, list) or not 1 <= len(values) <= 4097:
            raise ValueError("slice control needs 1..4097 samples")
        if any(type(x) not in (int, float) or not abs(x) <= 1e6 for x in values):
            raise ValueError("nonfinite or unbounded slice control")
        result[key] = tuple(values)
    return result


def value(samples, u):
    x = min(1., max(0., u)) * (len(samples) - 1)
    i = math.floor(x)
    return samples[i] + (samples[min(i+1, len(samples)-1)] - samples[i]) * (x-i)


def shader(name, samples, literal):
    if len(samples) == 1:
        return f"float {name}(uint tick){{return {literal(samples[0])};}}"
    last = len(samples)-1
    data = ",".join(literal(x) for x in samples)
    return f"""static const float {name}Keys[{last+1}]={{{data}}};
float {name}(uint tick){{
    float x=saturate(float(tick)/FILM_DURATION_TICKS)*{last}.0;
    uint i=min((uint)x,{last-1}u);
    return lerp({name}Keys[i],{name}Keys[i+1],x-i);
}}"""
