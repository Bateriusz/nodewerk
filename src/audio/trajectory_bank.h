#pragma once
// Shared NW-20 oscillator and stereo residual synthesis. NWAB1 is the exact
// audition body carried inside production NWAS v4. No PCM or source assets.
#include <algorithm>
#include <array>
#include <bit>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <utility>
#include <vector>

namespace nw::audio::trajectory {
inline constexpr std::uint32_t kRate = 48000, kToneHop = 960, kNoiseHop = 240;
inline constexpr std::size_t kSlots = 48, kBands = 8, kSin = 4096;
inline constexpr std::size_t kNwasV4Header = 16, kNwasLimit = 16u * 1024u * 1024u;
inline constexpr double Pi = 3.14159265358979323846;
struct Reader {
    const std::uint8_t* p;
    std::size_t remaining;
    bool ok = true;
    std::uint32_t get(unsigned n) noexcept {
        if (n > remaining) { ok=false; return 0; }
        std::uint32_t v=0;
        for (unsigned i=0;i<n;++i) v|=std::uint32_t(*p++)<<(8*i);
        remaining-=n; return v;
    }
    int s16() noexcept { const auto v=get(2); return v<32768u?int(v):int(v)-65536; }
};
struct Tone { double hz=0, left=0, right=0, delta=0; };
struct Noise { double left=0, right=0, corr=0; };
struct Score {
    std::uint32_t frames=0;
    std::size_t bands=0, peak_tones=0;
    std::array<std::array<unsigned,2>,kBands> edges{};
    std::vector<std::array<Tone,kSlots>> tone;
    std::vector<std::array<Noise,kBands>> noise;
};
// Passing no destination validates the complete wire body without allocation.
inline bool ReadBank(const std::uint8_t* bytes, std::size_t size, std::uint32_t expected_frames,
                     std::size_t voice_limit, Score* decoded = nullptr) {
    if (!bytes || size>32u*1024u*1024u) return false;
    Reader r{bytes,size};
    if (r.get(4)!=0x4241574eu || r.get(4)!=1 || r.get(4)!=kRate) return false;
    const auto frames=r.get(4);
    if (!frames || frames>600*kRate || (expected_frames && frames!=expected_frames) ||
        r.get(4)!=kToneHop || r.get(4)!=kNoiseHop || r.get(4)!=kSlots) return false;
    const auto bands=r.get(4);
    if (!bands || bands>kBands || bands*2u>voice_limit) return false;
    const auto nt=r.get(4), nn=r.get(4);
    if (nt!=(frames+kToneHop-1)/kToneHop+1 || nn!=(frames+kNoiseHop-1)/kNoiseHop+1 ||
        r.remaining<bands*4u+nt+std::size_t(nn)*bands*6u) return false;
    if (decoded) { decoded->frames=frames; decoded->bands=bands; }
    for (std::size_t j=0;j<bands;++j) {
        const auto lo=r.get(2),hi=r.get(2);
        if(lo<20||lo>=hi||hi>22000) return false;
        if(decoded) decoded->edges[j]={lo,hi};
    }
    const auto noise_bytes=std::size_t(nn)*bands*6u;
    if(decoded) decoded->tone.resize(nt);
    std::uint64_t prior=0;
    std::size_t peak=0;
    for(std::uint32_t i=0;i<nt;++i){
        if(r.remaining<=noise_bytes) return false;
        const auto count=r.get(1);
        if(count>22 || r.remaining-noise_bytes<std::size_t(count)*11u) return false;
        std::uint64_t bits=0;
        for(std::uint32_t j=0;j<count;++j) {
            const auto idx=r.get(1),f=r.get(4);
            if(idx>=kSlots||f<20000||f>20000000) return false;
            const auto bit=std::uint64_t{1}<<idx;
            if(bits&bit) return false;
            bits|=bit;
            const auto left=r.get(2),right=r.get(2);
            const auto delta=r.s16();
            if(decoded) decoded->tone[i][idx]={double(f)/1000.,double(left)/32768.,
                                               double(right)/32768.,double(delta)/65536.};
        }
        if(i && (i-1)*kToneHop<frames)
            peak=(std::max)(peak,std::size_t(std::popcount(bits|prior)));
        prior=bits;
    }
    if(!r.ok||r.remaining!=noise_bytes||peak+2u*bands>voice_limit) return false;
    if(decoded) {
        decoded->peak_tones=peak;
        decoded->noise.resize(nn);
        for(auto& row:decoded->noise) for(std::size_t b=0;b<bands;++b){
            const auto left=r.get(2),right=r.get(2);
            row[b]={double(left)/32768.,double(right)/32768.,double(r.s16())/32768.};
        }
    }
    return r.ok;
}
inline bool Decode(const std::vector<std::uint8_t>& bytes, Score& out) {
    if(!ReadBank(bytes.data(),bytes.size(),0,SIZE_MAX)) return false;
    Score decoded;
    if(!ReadBank(bytes.data(),bytes.size(),0,SIZE_MAX,&decoded)) return false;
    out=std::move(decoded);
    return true;
}
inline bool ReadNwasV4(const std::uint8_t* bytes, std::size_t size, std::size_t voice_limit,
                       Score* decoded = nullptr) {
    if (!bytes || size<kNwasV4Header || size>kNwasLimit) return false;
    Reader r{bytes,size};
    if(r.get(4)!=0x5341574eu || r.get(4)!=4u) return false;
    const auto frames=r.get(4);
    if(!frames || r.get(4)!=0u) return false;
    return ReadBank(r.p,r.remaining,frames,voice_limit,decoded);
}
struct Filter {
    double b0=0,b1=0,b2=0,a1=0,a2=0,s1=0,s2=0;
    void set(unsigned hz,bool high) noexcept {
        const double w=2*Pi*hz/kRate, c=std::cos(w);
        const double a=std::sin(w)/std::sqrt(2.), den=1.+a;
        b0=(high?1.+c:1.-c)*.5/den;
        b1=(high?-2.:2.)*b0;b2=b0;a1=-2.*c/den;a2=(1.-a)/den;
    }
    double process(double x) noexcept {
        const double y=b0*x+s1; s1=b1*x-a1*y+s2;s2=b2*x-a2*y;return y;
    }
};
struct BandState {
    struct Channel {
        Filter hi,lo;
        std::uint32_t rng=1;
        double step() noexcept {
            rng^=rng<<13;rng^=rng>>17;rng^=rng<<5;
            const double white=(double(rng)*(2./4294967296.)-1.)*1.7320508075688772;
            return lo.process(hi.process(white));
        }
    };
    Channel side[2]{};
    double norm=1;
    void init(unsigned lo,unsigned hi,unsigned index) noexcept {
        for(unsigned j=0;j<2;++j){
            side[j].hi.set(lo,true);side[j].lo.set(hi,false);
            side[j].rng=0x9e3779b9u*(2*index+j+1u);
        }
        // Normalize to unit RMS for unit-variance noise; no platform design table.
        auto hp=side[0].hi,lp=side[0].lo;
        double energy=0;
        for(int i=0;i<8192;++i){
            const auto y=lp.process(hp.process(i==0?1.:0.));energy+=y*y;
        }
        norm=1./std::sqrt(energy);
    }
};
class Stream {
    struct Osc {std::size_t slot; double f,df,l,dl,r,dr,p,dp;};
    struct Envelope { double l,dl,r,dr,c,dc,w,dw; };
    const Score& score_;
    std::array<double,kSin+1> sine_{};
    std::array<double,kSlots> phase_{};
    std::array<Osc,kSlots> osc_{};
    std::array<BandState,kBands> initial_bands_{},bands_{};
    std::array<Envelope,kBands> env_{};
    std::size_t active_=0;
    std::uint32_t tick_=0;
    static double wrap(double x) noexcept { return x-std::floor(x); }
    double sine(double phi) const noexcept {
        const double pos=wrap(phi)*double(kSin);
        // Rounding can turn a tiny negative wrapped phase into exactly 1.
        if (pos>=double(kSin)) return sine_[0];
        const auto idx=static_cast<std::size_t>(pos);const auto frac=pos-double(idx);
        return sine_[idx]+frac*(sine_[idx+1]-sine_[idx]);
    }
    void tonestep() noexcept {
        active_=0;const auto row=tick_/kToneHop;
        const auto& a=score_.tone[row];const auto& b=score_.tone[row+1];
        for(std::size_t j=0;j<kSlots;++j){
            if(!a[j].hz&&!b[j].hz)continue;
            const auto& start=a[j];const auto& end=b[j];
            const double f=(start.hz?start.hz:end.hz)/kRate;
            const double next=(end.hz?end.hz:start.hz)/kRate;
            const double p=start.hz?start.delta:end.delta;
            const double delta=end.hz?end.delta-p:0.;
            if(!start.hz) phase_[j]=wrap(.6180339887498949*double(j+1));
            osc_[active_++]={j,f,(next-f)/kToneHop,start.left,(end.left-start.left)/kToneHop,
                start.right,(end.right-start.right)/kToneHop,p,(delta-std::round(delta))/kToneHop};
        }
    }
    void noisestep() noexcept {
        const auto row=tick_/kNoiseHop;
        for(std::size_t j=0;j<score_.bands;++j){
            const auto a=score_.noise[row][j],b=score_.noise[row+1][j];
            const auto norm=bands_[j].norm;
            const auto w=std::sqrt((std::max)(0.,1.-a.corr*a.corr));
            const auto next=std::sqrt((std::max)(0.,1.-b.corr*b.corr));
            env_[j]={a.left*norm,(b.left-a.left)*norm/kNoiseHop,
                a.right*norm,(b.right-a.right)*norm/kNoiseHop,
                a.corr,(b.corr-a.corr)/kNoiseHop,w,(next-w)/kNoiseHop};
        }
    }
public:
    explicit Stream(const Score& s):score_(s){
        for(std::size_t i=0;i<=kSin;++i)sine_[i]=std::sin(2*Pi*double(i)/double(kSin));
        for(std::size_t j=0;j<s.bands;++j)initial_bands_[j].init(s.edges[j][0],s.edges[j][1],unsigned(j));
        reset();
    }
    std::uint64_t clipped=0,tone_samples=0;
    std::size_t peak_tones=0;
    void reset() noexcept {
        bands_=initial_bands_; phase_.fill(0.); tick_=0; active_=0;
        clipped=0; tone_samples=0; peak_tones=0;
    }
    std::uint32_t cursor() const noexcept { return tick_; }
    bool render(std::int16_t* out,std::size_t frames) noexcept {
        return render_mixed(out, frames, [](std::uint32_t, double&, double&) noexcept {});
    }
    // Offline experiments may add synthesized voices before the one PCM conversion.
    // The production route instantiates a no-op; its score and arithmetic are unchanged.
    template<class Mixer>
    bool render_mixed(std::int16_t* out,std::size_t frames,Mixer&& mix) noexcept {
        if(frames>score_.frames-tick_) return false;
        for(std::size_t i=0;i<frames;++i,++tick_){
            if(tick_%kToneHop==0) tonestep();
            if(tick_%kNoiseHop==0) noisestep();
            double l=0,r=0;
            for(std::size_t j=0;j<active_;++j){
                auto& v=osc_[j];auto& phi=phase_[v.slot];
                l+=v.l*sine(phi);r+=v.r*sine(phi+v.p);
                phi+=v.f;if(phi>=1)phi-=1;
                v.f+=v.df;v.l+=v.dl;v.r+=v.dr;v.p+=v.dp;
            }
            peak_tones=(std::max)(peak_tones,active_);tone_samples+=active_;
            for(std::size_t j=0;j<score_.bands;++j){
                auto& band=bands_[j];auto& e=env_[j];
                const auto x=band.side[0].step(),y=band.side[1].step();
                l+=e.l*x;r+=e.r*(e.c*x+e.w*y);
                e.l+=e.dl;e.r+=e.dr;e.c+=e.dc;e.w+=e.dw;
            }
            mix(tick_,l,r);
            const auto pcm=[this](double x){
                // Common -6.94 dB modelling headroom before PCM16 conversion;
                // listening masters later receive equal loudness/headroom treatment.
                x*=.45*32767.; if(x>32767||x< -32768)++clipped;
                return static_cast<std::int16_t>(std::llround(std::clamp(x,-32768.,32767.)));
            };
            if(out){ out[i*2]=pcm(l);out[i*2+1]=pcm(r); }
        }
        return true;
    }
};
} // namespace nw::audio::trajectory
