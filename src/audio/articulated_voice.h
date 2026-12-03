#pragma once
// NW-22 opt-in instruments. No source samples, spectrograms or recorded stems.
// All envelope times and event positions are integral 48 kHz sample ticks.
#include "trajectory_bank.h"

namespace nw::audio::articulation {
using trajectory::kRate;
struct BassPatch {
    unsigned square, level, cutoff_hz, sweep_hz, resonance_q100, decay, release, slide;
};
struct DrumPatch {
    unsigned level, start_hz, end_hz, pitch_decay, body_decay, noise_hz, noise_decay, noise_mix, attack;
};
struct Note {unsigned tick, gate, mhz, velocity, legato;};
struct Hit {unsigned tick, velocity;};
struct Score {
    BassPatch bass{};
    DrumPatch drum{};
    std::vector<Note> notes;
    std::vector<Hit> hits;
};
inline bool decode(const std::vector<std::uint8_t>& bytes, unsigned duration, Score& out) {
    trajectory::Reader r{bytes.data(),bytes.size()};
    const auto word=[&](){return r.get(4);};
    if(word()!=0x3232584eu || word()!=1 || word()!=duration || duration==0 || duration>600*kRate) return false;
    Score s; auto& b=s.bass; auto& d=s.drum;
    b={word(),word(),word(),word(),word(),word(),word(),word()};
    d={word(),word(),word(),word(),word(),word(),word(),word(),word()};
    auto n=word(),h=word();
    if(!r.ok||n>65536||h>65536||r.remaining!=std::size_t(20)*n+std::size_t(8)*h) return false;
    if(b.square>1||b.level>1000||b.cutoff_hz<30||b.cutoff_hz>8000||b.sweep_hz>10000||
       b.resonance_q100<50||b.resonance_q100>1200||!b.decay||b.decay>kRate||
       !b.release||b.release>kRate||!b.slide||b.slide>kRate||
       d.level>1000||d.start_hz<20||d.start_hz>4000||d.end_hz<20||d.end_hz>4000||
       !d.pitch_decay||d.pitch_decay>kRate||!d.body_decay||d.body_decay>kRate||
       d.noise_hz<50||d.noise_hz>16000||!d.noise_decay||d.noise_decay>kRate||
       d.noise_mix>1000||!d.attack||d.attack>kRate/10) return false;
    for(unsigned i=0;i<n;++i){
        Note e{word(),word(),word(),word(),word()};
        if(e.tick>=duration||!e.gate||e.gate>duration-e.tick||e.mhz<20000||e.mhz>3000000||
           e.velocity>1000||e.legato>1||(i && e.tick < s.notes.back().tick+s.notes.back().gate)||
           (e.legato && (!i||e.tick!=s.notes.back().tick+s.notes.back().gate))) return false;
        s.notes.push_back(e);
    }
    for(unsigned i=0;i<h;++i){
        Hit e{word(),word()};
        if(e.tick>=duration||e.velocity>1000||(i && e.tick<=s.hits.back().tick)) return false;
        s.hits.push_back(e);
    }
    if(!r.ok)return false;
    out=std::move(s);return true;
}
inline double pole(unsigned ticks) noexcept {return std::exp(-1./double(ticks));}
// PolyBLEP avoids the worst discontinuity aliasing on saw/square edges.
inline double step_residual(double p,double dt) noexcept {
    if(p<dt){p/=dt;return 2*p-p*p-1;}
    if(p>1-dt){p=(p-1)/dt;return p*p+2*p+1;}
    return 0;
}
class Voices {
    const Score& s;
    std::size_t ni=0, hi=0;
    double phi=0,hz=0,target=0,amp=0,gain=0,filter_env=0,ic1=0,ic2=0,drum_phase=0;
    unsigned off=0,hit_start=0; bool held=false,drum_active=false;
    double hit_level=0,body=0,sweep=0,noise=0,noise_lp=0;
    std::uint32_t rng=0x9e3779b9u;
    double decay,release,glide,body_r,pitch_r,noise_r,lp;
public:
    explicit Voices(const Score& score):s(score),decay(pole(s.bass.decay)),release(pole(s.bass.release)),
        glide(pole(s.bass.slide)),body_r(pole(s.drum.body_decay)),pitch_r(pole(s.drum.pitch_decay)),
        noise_r(pole(s.drum.noise_decay)),lp(1-std::exp(-2*trajectory::Pi*s.drum.noise_hz/kRate)){}
    void operator()(std::uint32_t t,double& l,double& r) noexcept {
        if(ni<s.notes.size() && s.notes[ni].tick==t){
            const auto& e=s.notes[ni++]; target=e.mhz*.001; gain=e.velocity*.001;
            if(!e.legato){hz=target;filter_env=.35+.65*gain;}
            else filter_env=(std::max)(filter_env,.28*gain);
            held=true;off=t+e.gate;
        }
        if(held && t==off) held=false;
        double v=0;
        if(held||amp>1.e-7){
            amp=held?amp+(.007*(gain-amp)):amp*release;
            hz=target+(hz-target)*glide;
            const double dt=hz/kRate;
            double wave=2*phi-1-step_residual(phi,dt);
            if(s.bass.square){
                const double half=phi<.5?phi+.5:phi-.5;
                wave=(phi<.5?1.:-1.)+step_residual(phi,dt)-step_residual(half,dt);
            }
            phi+=dt; if(phi>=1)phi-=1;
            // Topology-preserving state-variable low pass. Accent opens the envelope.
            const double cutoff=s.bass.cutoff_hz+s.bass.sweep_hz*filter_env;
            const double g=std::tan(trajectory::Pi*cutoff/kRate), k=100./s.bass.resonance_q100;
            const double band=(ic1+g*(wave-ic2))/(1+g*(g+k));
            const double low=ic2+g*band;
            ic1=2*band-ic1;ic2=2*low-ic2;filter_env*=decay;
            v=low*amp*(s.bass.level*.001);
        }
        if(hi<s.hits.size() && s.hits[hi].tick==t){
            hit_level=s.hits[hi++].velocity*.001;hit_start=t;drum_active=true;
            body=sweep=noise=1;drum_phase=0;noise_lp=0;
        }
        if(drum_active) {
            const double env=(std::min)(1.,double(t-hit_start)/s.drum.attack);
            const double f=s.drum.end_hz+(double(s.drum.start_hz)-s.drum.end_hz)*sweep;
            rng^=rng<<13;rng^=rng>>17;rng^=rng<<5;
            const double white=double(rng)*(2./4294967296.)-1.;
            noise_lp+=lp*(white-noise_lp);
            const double n=s.drum.noise_mix*.001;
            v+=hit_level*s.drum.level*.001*env*((1-n)*body*std::sin(2*trajectory::Pi*drum_phase)+
                  n*noise*(white-noise_lp));
            drum_phase+=f/kRate;if(drum_phase>=1)drum_phase-=1;
            body*=body_r;noise*=noise_r;sweep*=pitch_r;
            drum_active=(std::max)(body,noise)>1.e-7;
        }
        l+=v;r+=v;
    }
};
}
