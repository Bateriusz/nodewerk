namespace retained_v12_detail {
using V = std::array<float,3u>;
struct Affine { std::array<V,3u> rows; V translation; };
using Word = std::uint32_t;
using Reader = std::function<Word(std::size_t)>;

float Q(double value) {
    volatile float rounded = static_cast<float>(value);
    const auto word = std::bit_cast<Word>(static_cast<float>(rounded));
    return std::bit_cast<float>(word & 0x7f800000u ? word : word & 0x80000000u);
}
float Float(Word word) { return std::bit_cast<float>(word); }
bool Values(const Reader& word, std::size_t at, std::size_t count, float low, float high) {
    for (auto k = 0u; k < count; ++k)
        if (!RetainedRecipeFloat(word(at+k),low,high)) return false;
    return true;
}
bool Zero(const Reader& word, std::size_t at, std::size_t count) {
    for (auto k = 0u; k < count; ++k) if (word(at+k)) return false;
    return true;
}

std::pair<float,float> SinCos(float turns) {
    const auto absolute = std::abs(turns);
    auto quadrant = static_cast<Word>(std::floor(Q(double(absolute)*4.0)));
    auto residual = Q(double(absolute)-Q(double(quadrant)*.25));
    if (residual > .125f) { residual=Q(double(residual)-.25);++quadrant; }
    const auto angle=Q(double(residual)*Float(0x40c90fdbu)), z=Q(double(angle)*angle);
    auto poly = [&](std::initializer_list<Word> words) {
        auto i=words.begin();auto r=Float(*i++);
        for (;i!=words.end();++i) r=Q(double(Float(*i))+Q(double(z)*r));
        return r;
    };
    const auto s=Q(double(angle)*poly({0xb2d7322bu,0x3638ef1du,0xb9500d01u,0x3c088889u,0xbe2aaaabu,0x3f800000u}));
    const auto c=poly({0x310f76c7u,0xb493f27eu,0x37d00d01u,0xbab60b61u,0x3d2aaaabu,0xbf000000u,0x3f800000u});
    constexpr int sw[4]{0,1,0,1},sign[4]{1,1,-1,-1},csw[4]{1,0,1,0},csign[4]{1,-1,-1,1};
    const auto q=quadrant&3u;
    const auto sn=(sw[q]?c:s)*static_cast<float>(sign[q]);
    return {std::signbit(turns)?-sn:sn,(csw[q]?c:s)*static_cast<float>(csign[q])};
}
float Dot(const V& a,const V& b) {
    return Q(double(Q(double(Q(double(a[0])*b[0]))+Q(double(a[1])*b[1])))+Q(double(a[2])*b[2]));
}
V Delta(const V& a,const V& b) {
    return {Q(double(a[0])-b[0]),Q(double(a[1])-b[1]),Q(double(a[2])-b[2])};
}
V Cross(const V& a,const V& b) {
    V c{};
    for (auto i=0u;i<3u;++i) {
        const auto j=(i+1u)%3u,k=(i+2u)%3u;
        c[i]=Q(double(Q(double(a[j])*b[k]))-Q(double(a[k])*b[j]));
    }
    return c;
}
Affine Transform(const std::array<float,9>& s) {
    Affine result{{V{1,0,0},V{0,1,0},V{0,0,1}},V{s[6],s[7],s[8]}};
    if (std::max({std::abs(s[3]),std::abs(s[4]),std::abs(s[5])})>=1e-6f) {
        const auto [sx,cx]=SinCos(s[3]);const auto [sy,cy]=SinCos(s[4]);const auto [sz,cz]=SinCos(s[5]);
        result.rows={{
            {Q(double(cy)*cz),Q(double(cy)*sz),-sy},
            {Q(double(Q(-double(cx)*sz))+Q(double(Q(double(sx)*sy))*cz)),
             Q(double(Q(double(cx)*cz))+Q(double(Q(double(sx)*sy))*sz)),Q(double(sx)*cy)},
            {Q(double(Q(double(sx)*sz))+Q(double(Q(double(cx)*sy))*cz)),
             Q(double(Q(-double(sx)*cz))+Q(double(Q(double(cx)*sy))*sz)),Q(double(cx)*cy)}}};
    }
    for (auto i=0u;i<3u;++i) for (auto& f:result.rows[i]) f=Q(double(s[i])*f);
    return result;
}
V Apply(const V& p,const Affine& matrix) {
    V value{};
    for (auto i=0u;i<3u;++i)
        value[i]=Q(double(Dot(p,{matrix.rows[0][i],matrix.rows[1][i],matrix.rows[2][i]}))+matrix.translation[i]);
    return value;
}
Affine Compose(const Affine& a,const Affine& b) {
    Affine result{};
    result.translation=Apply(a.translation,b);
    auto linear=b;linear.translation={0,0,0};
    for (auto k=0u;k<3u;++k) result.rows[k]=Apply(a.rows[k],linear);
    return result;
}
bool Bounded(const V& v,float limit) {
    return std::all_of(v.begin(),v.end(),[&](float x){ return std::isfinite(x)&&std::abs(x)<=limit; });
}
bool FiniteTriangle(const V& a,const V& b,const V& c) {
    const auto normal=Cross(Delta(b,a),Delta(c,a));
    const auto squared=Dot(normal,normal);
    return std::isfinite(squared)&&squared>=0x1p-64f;
}
bool Srt(const Reader& word,std::size_t at,float low,float high,float limit) {
    return Values(word,at,3u,low,high) && Values(word,at+3u,3u,-16,16) && Values(word,at+6u,3u,-limit,limit);
}
std::array<float,9> SrtValues(const Reader& word,std::size_t at) {
    std::array<float,9> s{};
    for(auto i=0u;i<9u;++i) s[i]=Float(word(at+i));
    return s;
}

// Positive binary32 endpoints in [.25,2] and all adjacent midpoints are
// integral in units of 2^-26. Each midpoint numerator is below 2^27, so
// 57 little-endian limbs hold its exact power through count 67.
constexpr bool AboveImageMidpoint(Word source,Word midpoint,Word count,Word lower) {
    std::array<Word,57> power{1u},scaled{};
    const auto shift=26u*(count-1u);
    const auto rhs=std::uint64_t{source}<<(shift%32u);
    scaled[shift/32u]=static_cast<Word>(rhs);
    scaled[shift/32u+1u]=static_cast<Word>(rhs>>32u);
    for(Word i=0u;i<count;++i) {
        std::uint64_t carry=0u;
        for(auto& limb:power) {
            const auto product=std::uint64_t{limb}*midpoint+carry;
            limb=static_cast<Word>(product);
            carry=product>>32u;
        }
    }
    for(auto i=power.size();i>0u;--i)
        if(scaled[i-1u]!=power[i-1u]) return scaled[i-1u]>power[i-1u];
    return (lower&1u)!=0u; // On a tie, choose the even endpoint.
}
static_assert(!AboveImageMidpoint(1u<<24u,1u<<25u,2u,0u));
static_assert(AboveImageMidpoint(1u<<24u,1u<<25u,2u,1u));
static_assert(!AboveImageMidpoint(1u<<24u,(1u<<25u)+1u,2u,1u));
static_assert(AboveImageMidpoint(1u<<24u,(1u<<25u)-1u,2u,0u));

float ImageRoot(float magnitude,Word count) {
    const auto source=static_cast<Word>(double(magnitude)*0x1p26);
    Word lower=0x3e800000u,upper=0x40000000u;
    while(lower<upper) {
        const auto middle=(lower+upper)/2u;
        const auto midpoint=static_cast<Word>((double(Float(middle))+Float(middle+1u))*0x1p25);
        if(AboveImageMidpoint(source,midpoint,count,middle)) lower=middle+1u;
        else upper=middle;
    }
    return Float(lower);
}

bool Image(const ParameterRecord& p,std::uint32_t table,std::size_t ordinal,RetainedV12Image& image) {
    const auto word=[&](auto n){return ReadU32(p.value.data()+4u*n);};
    if(p.value.size()<48u || word(0)!=0x31495052u || word(1)!=1u || word(2)!=table || word(3)!=ordinal ||
        word(4)!=image.width || word(5)!=image.height || word(7)<1u || word(7)>16u ||
        word(8)>1u || word(9)>1u || word(10)||word(11) ||
        p.value.size()!=48u+44u*word(7)+36u*word(8)+24u*word(9)) return false;
    auto at=12u;
    for(auto i=0u;i<word(7);++i,at+=11u)
        if(!Values(word,at,2u,-2,2)||!Values(word,at+2u,4u,0,2)||!Values(word,at+6u,1u,0,1)||
            !Values(word,at+7u,1u,0,4)||word(at+9u)>2u||word(at+10u)) return false;
    const auto area=image.width*image.height;
    image.stages.emplace_back("RetainedImageProgramGlowCS",area);
    // The full declared affine box at the largest extent is below 2^31.
    // The separation from the limit does not depend on host pow or LUT bits:
    // |scale| >= .25, each trig term <= 1+2^-16 and normalized center <=2.
    // A repeat uses the signed root delta at every copy, with no division
    // by count. The final direct affine is checked at its original scale.
    auto affine = [&](auto pos, auto count) {
        if(!Values(word,pos,5u,-2,2)||(word(pos+5u)!=0u&&word(pos+5u)!=3u)) return false;
        for(auto j=1u;j<=2u;++j) {
            const auto scale=Float(word(pos+j));
            if(std::abs(scale)<.25f) return false;
            if(count) {
                const auto root=std::copysign(ImageRoot(std::abs(scale),count),scale);
                const auto delta=Q(double(root)-1.0);
                for(auto n=1u;n<=count;++n)
                    if(std::abs(Q(double(Q(double(delta)*n))+1.0))<.25f) return false;
            }
        }
        return true;
    };
    if(word(8u)) {
        const auto count=word(at+6u);
        if(!count||count>67u||!affine(at,count)) return false;
        image.stages.emplace_back("RetainedImageProgramSeedCS",area);
        for(auto i=0u;i<count;++i) {
            if(word(at+8u)!=0xffffffffu) image.stages.emplace_back("RetainedImageProgramFadeCS",area);
            image.stages.emplace_back("RetainedImageProgramCopyCS",area);
        }
        at+=9u;
    }
    if(word(9u)) {
        if(!affine(at,0u)) return false;
        image.stages.emplace_back("RetainedImageProgramAffineCS",area);
    }
    image.stages.emplace_back("RetainedImageProgramStoreCS",area);
    for(auto width=image.width/2u;width;width/=2u) image.stages.emplace_back("RetainedImageProgramMipCS",width*width);
    return image.stages.size()<=147u;
}

struct PoseModel {
    std::uint32_t count;
    double parent_scale, parent_move, step_scale, step_move, inner_scale, inner_move, shift;
};
struct Pose {
    std::uint32_t duration=0u,result=0u;
    std::array<double,3u> camera{};
    std::vector<PoseModel> models;
};

bool ModelSupport(const PoseModel& m,double radius) {
    constexpr double reserve=1.0+0x1p-12;
    auto bound=reserve*(m.inner_scale*radius+m.inner_move)+m.shift;
    auto peak=bound;
    for(auto i=1u;i<m.count;++i) {
        bound=m.step_scale*reserve*bound+reserve*m.step_move;
        peak=(std::max)(peak,bound);
    }
    return m.parent_scale*reserve*peak+reserve*m.parent_move<=128.0 &&
        m.parent_scale*m.inner_scale*reserve*reserve*(std::max)(1.0,std::pow(m.step_scale*reserve,m.count-1u))<=128.0;
}

// Singular-value bounds for the rounded linear part, independent of the
// position/radius test. The reserve covers the Euler and dot-product errors.
struct LinearBounds { float low,high; };
LinearBounds ScaleBounds(const Reader& word,std::size_t at) {
    const V scale{Float(word(at)),Float(word(at+1u)),Float(word(at+2u))};
    const auto [low,high]=std::minmax_element(scale.begin(),scale.end());
    return {Q(double(*low)*(1.0-0x1p-12)),Q(double(*high)*(1.0+0x1p-12))};
}
LinearBounds ThenBounds(LinearBounds a,LinearBounds b) {
    const auto low=Q(double(a.low)*b.low),high=Q(double(a.high)*b.high);
    const auto delta=Q(double(high)*0x1p-12);
    return {Q(double(low)-delta),Q(double(high)+delta)};
}

bool ReadPose(const ParameterRecord& p,const RetainedV12Shape& shape,Pose& out) {
    const auto word=[&](auto n){return ReadU32(p.value.data()+4u*n);};
    if(p.value.size()<88u || word(0)!=0x31504652u || word(1)!=1u || word(2)!=shape.window.table || !word(3)||
        !word(4)||word(4)>0xfffffffeu||!word(5)||word(5)>65535u||!word(6)||word(6)>65535u||
        std::gcd(word(5),word(6))!=1u||word(7)>=word(6)||word(8)>word(9)||!std::has_single_bit(word(9))||
        word(9)>(1u<<24u)||std::uint64_t{word(4)}*word(5)+word(7)>0xffffffffu||
        word(8)+(std::uint64_t{word(4)}*word(5)+word(7))/word(6)>0xffffffffu||
        (word(12)!=6u&&word(12)!=9u) || bool(word(10))!=(word(12)==9u)||word(10)>32u||
        !Values(word,11u,1u,-4,4)||(!word(10)&&word(11)) || !word(13)||word(13)>8u||
        word(14)!=shape.window.model_count||word(15)||word(16)||
        !Values(word,17u,1u,.0625f,16)||!Values(word,18u,2u,.125f,16)||!Values(word,20u,2u,-1,1)) return false;
    out.duration=word(4);out.result=word(3);
    std::size_t at=22u,total_keys=0u;
    std::array<double,9u> hull{};
    for(auto i=0u;i<word(12);++i) {
        if(at>=p.value.size()/4u) return false;
        const auto n=word(at++);
        if(n<2u||n>32u||at+2u*n>p.value.size()/4u||word(at+2u*(n-1u))!=0x3f800000u||
            (word(at)&0x7fffffffu)) return false;
        total_keys+=n;
        std::vector<std::pair<float,float>> keys;
        const auto limit=i>=3u&&i<6u?16.0f:128.0f;
        for(auto k=0u;k<n;++k) {
            if(!Values(word,at,1u,0,1)||!Values(word,at+1u,1u,-limit,limit)) return false;
            const auto t=Float(word(at)),value=Float(word(at+1u));
            if(k&&double(t)-keys.back().first<0x1p-16) return false;
            keys.emplace_back(t,value);
            at+=2u;
        }
        double maximum=0.0;
        for(auto k=0u;k+1u<n;++k) {
            const auto [a,x]=keys[k];const auto [b,y]=keys[k+1u];
            const auto span=Q(double(b)-a),difference=Q(double(y)-x);
            const auto before=k?Q(double(Q(double(span)*Q(double(y)-keys[k-1u].second)))/Q(double(b)-keys[k-1u].first)):difference;
            const auto after=k+2u<n?Q(double(Q(double(span)*Q(double(keys[k+2u].second)-x)))/Q(double(keys[k+2u].first)-a)):difference;
            const auto c3=Q(double(Q(double(before)+after))-Q(2.0*difference));
            const auto c2=Q(double(Q(double(Q(3.0*difference))-Q(2.0*before)))-after);
            if(!std::isfinite(c3)||!std::isfinite(c2)||std::max({std::abs(c3),std::abs(c2),std::abs(before)})>4096.0f) return false;
            // Equivalent cubic Bezier control hull. The extra dyadic reserve
            // covers the closed, staged scalar evaluation envelope.
            const auto error=(1.0+std::abs(double(c3))+std::abs(double(c2))+std::abs(double(before))+std::abs(double(x)))*0x1p-20;
            maximum=(std::max)(maximum,(std::max)({std::abs(double(x)),std::abs(double(y)),
                std::abs(double(x)+before/3.0),std::abs(double(x)+(2.0*before+c2)/3.0),
                std::abs(double(x)+before+c2+c3)})+error);
        }
        hull[i]=std::nextafter(maximum,std::numeric_limits<double>::infinity());
    }
    const auto result_words=p.value.size()/4u;
    if(total_keys>128u||at+37u*word(13)!=result_words) return false;
    for(auto i=0u;i<3u;++i) {
        out.camera[i]=hull[i]+std::abs(Float(word(11u)))*hull[6u+i];
        if(out.camera[i]>127.0||hull[3u+i]>16.0)return false;
    }
    std::uint32_t rows=1u;
    for(auto i=0u;i<word(13);++i,at+=37u) {
        const auto count=word(at),cycles=word(at+34u);
        if(!count||count>31u||cycles>32u||!Srt(word,at+1u,.125f,32,64)||!Srt(word,at+13u,.125f,32,64)||
            !Srt(word,at+25u,.125f,32,64)||!Values(word,at+10u,3u,-16,16)||!Values(word,at+22u,3u,-16,16))
            return false;
        for(auto k=0u;k<3u;++k) if(std::abs(Float(word(at+4u+k))+Float(word(at+10u+k)))>16.0f||
            std::abs(Float(word(at+16u+k))+Float(word(at+22u+k)))>16.0f) return false;
        const auto largest_scale = [&](auto a){return std::max({Float(word(a)),Float(word(a+1u)),Float(word(a+2u))});};
        const auto translation = [&](auto a){return filmwire::VectorNorm3(double(Float(word(a+6u))),double(Float(word(a+7u))),double(Float(word(a+8u))));};
        if(cycles) {
            if(word(12)!=9u||!Values(word,at+35u,1u,-16,16)||!Values(word,at+36u,1u,-4,4)||
                !(word(at+36u)&0x7fffffffu)) return false;
        } else {
            if(word(at+25u)!=0x3f800000u||word(at+26u)!=0x3f800000u||word(at+27u)!=0x3f800000u||
                !Zero(word,at+28u,6u)||word(at+35u)||word(at+36u))return false;
        }
        const auto jump=std::abs(Float(word(at+36u)))*filmwire::VectorNorm3(hull[6],hull[7],hull[8])*(1.0+0x1p-12);
        PoseModel model{count,largest_scale(at+1u),translation(at+1u),largest_scale(at+13u),translation(at+13u),
                        largest_scale(at+25u),translation(at+25u),jump};
        if(!ModelSupport(model,0.0)) return false;
        rows+=count;
        auto stack=ScaleBounds(word,at+1u);
        const auto step=ScaleBounds(word,at+13u),inner=ScaleBounds(word,at+25u);
        for(auto j=0u;j<count;++j) {
            // The Grid translation is linear identity. Its inner transform
            // applies only to the emitted row, before advancing the prefix.
            const auto row=cycles?ThenBounds(inner,stack):stack;
            if(!(row.low>=0x1p-16f&&row.low>=row.high/16.0f&&row.high<=256.0f))return false;
            out.models.push_back(model);
            if(j+1u<count)stack=ThenBounds(step,stack);
        }
    }
    return rows==shape.window.model_count;
}

struct Face {
    std::vector<Word> ids;
    std::vector<V> uv;
    Word mask = 0u;
    std::vector<Word> aliases;
    Word center = 0xffffffffu;
};
struct Seed {
    std::vector<V> positions;
    std::vector<Word> masks;
    std::vector<Face> faces;
    std::vector<std::vector<std::pair<Word,Word>>> source_fans;
    std::set<std::pair<Word,Word>> creases;
};

std::pair<Word,Word> Edge(Word a,Word b) { return {(std::min)(a,b),(std::max)(a,b)}; }

V Normal(const Seed& seed,const Face& face) {
    const auto& a=seed.positions[face.ids.back()];
    return Cross(Delta(seed.positions[face.ids[0]],a),Delta(seed.positions[face.ids[1]],a));
}

bool CheckFaces(const Seed& seed,double& radius) {
    for(const auto& position:seed.positions) {
        if(!Bounded(position,128.0f))return false;
        radius=(std::max)(radius,filmwire::VectorNorm3(double(position[0]),double(position[1]),double(position[2])));
    }
    for(const auto& face:seed.faces) {
        if(face.center!=0xffffffffu) {
            for(auto i=0u;i<face.ids.size();++i) if(!FiniteTriangle(seed.positions[face.center],
                seed.positions[face.ids[i]],seed.positions[face.ids[(i+1u)%face.ids.size()]])) return false;
        }else for(auto i=1u;i+1u<face.ids.size();++i)
            if(!FiniteTriangle(seed.positions[face.ids[0]],seed.positions[face.ids[i]],seed.positions[face.ids[i+1u]]))
                return false;
        for(const auto& uv:face.uv)if(!Bounded(uv,4096.0f))return false;
    }
    return true;
}

Seed Cylinder(Word n,bool bottom) {
    Seed result;
    const auto initial=n*(n-1u)/2u-3u;
    const auto bottom_y=bottom?0.0f:-.5f;
    for(auto y:{bottom_y,bottom_y+1.0f})
        for(auto i=0u;i<n;++i) {
            const auto& ring=kRetainedCylinderRingWords[initial+i];
            result.positions.push_back({Float(ring[0]),y,Float(ring[1])});
        }
    for(auto i=0u;i<n;++i) {
        const auto j=(i+1u)%n;
        const auto a=Q(double(i)/n),b=Q(double(i+1u)/n);
        result.faces.push_back({{i,i+n,j+n,j},{{a,1,0},{a,0,0},{b,0,0},{b,1,0}}});
        result.creases.insert(Edge(i,j));result.creases.insert(Edge(i+n,j+n));
    }
    for(auto cap=0u;cap<2u;++cap) {
        Face face;
        face.mask=1u;
        V center{};
        const auto inverse=Q(1.0/n);
        for(auto i=0u;i<n;++i) {
            const auto index=cap?n-1u-i+n:i;
            const auto& p=result.positions[i+cap*n];
            for(auto k=0u;k<3u;++k)center[k]=Q(double(center[k])+Q(double(p[k])*inverse));
            const auto& q=result.positions[index];
            const V coords{Q(double(q[0])+.5),Q(.5-(cap?1.0:-1.0)*q[2]),0};
            face.ids.push_back(index);face.uv.push_back(coords);
        }
        if(n!=3u) {
            face.center=static_cast<Word>(result.positions.size());center[1]=bottom_y+static_cast<float>(cap);
            result.positions.push_back(center);
        }
        result.faces.push_back(std::move(face));
    }
    result.masks.assign(result.positions.size(),1u);
    return result;
}

Seed Torus(Word n,Word m,float outer,float inner,float phase) {
    Seed result;
    std::vector<V> ring;
    for(auto i=0u;i<m;++i) {
        const auto [sine,cosine]=SinCos(Q(double(Q(double(phase)/m))+Q(double(i)/m)));
        ring.push_back({Q(double(Q(double(sine)*inner))-outer),Q(-double(cosine)*inner),0});
    }
    const auto rotation=Transform({1,1,1,0,Q(1.0/n),0,0,0,0});
    for(auto i=0u;i<n;++i) {
        result.positions.insert(result.positions.end(),ring.begin(),ring.end());
        for(auto j=0u;j<m;++j) {
            const auto next=(i+1u)%n,k=(j+1u)%m;
            const auto a=Q(double(j)/m),b=Q(double(j+1u)/m),c=Q(double(i)/n),d=Q(double(i+1u)/n);
            result.faces.push_back({{i*m+j,next*m+j,next*m+k,i*m+k},{{a,c,0},{a,d,0},{b,d,0},{b,c,0}}});
        }
        if(i+1u<n)for(auto& p:ring)p=Apply(p,rotation);
    }
    result.masks.assign(result.positions.size(),0u);
    return result;
}

Seed Box(Word flags) {
    Seed result;
    for(auto i=0u;i<8u;++i)
        result.positions.push_back({i&1u?.5f:-.5f,i&2u?((flags&4u)?1.0f:.5f):((flags&4u)?0.0f:-.5f),i&4u?.5f:-.5f});
    constexpr Word sides[6][4]{{0,4,6,2},{1,3,7,5},{0,1,5,4},{2,6,7,3},{0,2,3,1},{4,5,7,6}};
    for(auto side=0u;side<6u;++side) {
        Face face;
        const auto sign=side&1u?1.0f:-1.0f;
        for(auto i:sides[side]) {
            auto p=result.positions[i];if(flags&4u)p[1]-=.5f;
            V uv=side<2u?V{sign*p[2]+.5f,.5f-p[1],0}:side<4u?V{p[0]+.5f,.5f-sign*p[2],0}:V{.5f-sign*p[0],.5f-p[1],0};
            if(flags&2u)uv[0]+=side==4u?1.0f:side==1u?2.0f:side==5u?3.0f:0.0f;
            face.ids.push_back(i);face.uv.push_back(uv);
        }
        if(flags&1u)for(auto i=0u;i<4u;++i)result.creases.insert(Edge(face.ids[i],face.ids[(i+1u)%4u]));
        result.faces.push_back(std::move(face));
    }
    result.masks.assign(result.positions.size(),0u);
    return result;
}

bool Sphere(Word n,Word m,Seed& seed) {
    using namespace retained_prototype_detail;
    Tables tables;
    Word welded=0u;
    if(!BuildSphere(n,m,tables,welded))return false;
    Geometry evaluated{tables};
    if(!evaluated.SpherePositions(n,m))return false;
    seed.positions=std::move(evaluated.positions);
    seed.masks.assign(seed.positions.size(),0u);
    for(auto i=0u;i<Count(tables,retained_prototype_detail::Face);++i) {
        retained_v12_detail::Face face;
        const auto start=tables[retained_prototype_detail::Face][2u*i],count=tables[retained_prototype_detail::Face][2u*i+1u];
        for(auto j=0u;j<count;++j) {
            const auto alias=tables[Corner][start+j];
            face.ids.push_back(tables[Alias][alias]);face.aliases.push_back(alias);face.uv.emplace_back();
        }
        seed.faces.push_back(std::move(face));
    }
    for(auto i=0u;i+1u<tables[NormalStart].size();++i) {
        std::vector<std::pair<Word,Word>> neighbors;
        for(auto j=tables[NormalStart][i];j<tables[NormalStart][i+1u];++j)
            neighbors.emplace_back(tables[NormalPair][j*2u],tables[NormalPair][j*2u+1u]);
        seed.source_fans.push_back(std::move(neighbors));
    }
    return seed.positions.size()==welded;
}

bool ApplyTransform(Seed& seed,const Affine& matrix,Word mask) {
    for(auto i=0u;i<seed.positions.size();++i)
        if(!mask||(seed.masks[i]&mask)){
            seed.positions[i]=Apply(seed.positions[i],matrix);
            if(!Bounded(seed.positions[i],128.0f))return false;
        }
    double unused=0;
    return CheckFaces(seed,unused);
}

bool Crease(Seed& seed,float turns) {
    const auto threshold=SinCos(Q(double(turns)*.25)).second;
    std::map<std::pair<Word,Word>,std::vector<V>> edges;
    for(const auto& face:seed.faces) {
        auto n=Normal(seed,face);const auto norm=Q(std::sqrt(double(Dot(n,n))));
        if(!std::isfinite(norm)||norm<0x1p-32f)return false;
        for(auto& q:n)q=Q(double(q)/norm);
        for(auto i=0u;i<face.ids.size();++i)edges[Edge(face.ids[i],face.ids[(i+1u)%face.ids.size()])].push_back(n);
    }
    for(const auto& [key,adjacent]:edges) {
        if(adjacent.size()!=2u)return false;
        if(std::abs(Dot(adjacent[0],adjacent[1]))<threshold)seed.creases.insert(key);
    }
    seed.source_fans.clear();
    return true;
}

bool Fan(const Seed& seed,Word corner,const std::vector<std::pair<Word,Word>>& edges,V& unit) {
    V normal{};const auto& p=seed.positions[corner];
    for(const auto& [x,y]:edges) {
        const auto a=Delta(seed.positions[x],p),b=Delta(seed.positions[y],p);
        const auto denom=Q(double(Dot(a,a))*Dot(b,b));
        if(denom<=1e-20f)continue;
        const auto inverse=Q(1.0/denom);
        const auto area=Cross(a,b);
        for(auto i=0u;i<3u;++i) {
            const auto delta=Q(double(area[i])*inverse);
            if(!std::isfinite(delta)||std::abs(delta)>0x1p36f)return false;
            normal[i]=Q(double(normal[i])+delta);
        }
        if(!Bounded(normal,0x1p51f))return false;
    }
    const auto square=Dot(normal,normal);
    if(!(square>=0x1p-64f&&square<=0x1p104f))return false;
    const auto length=Q(std::sqrt(double(square)));
    for(auto i=0u;i<3u;++i)unit[i]=Q(double(normal[i])/length);
    return true;
}

bool Normals(const Seed& seed,std::map<std::pair<Word,Word>,V>& units) {
    if(!seed.source_fans.empty()) {
        for(auto i=0u;i<seed.faces.size();++i)
            for(auto j=0u;j<seed.faces[i].ids.size();++j) {
                const auto id=seed.faces[i].ids[j];
                if(!Fan(seed,id,seed.source_fans[seed.faces[i].aliases[j]],units[{i,id}]))return false;
            }
        return true;
    }
    using Key=std::pair<Word,Word>;
    std::map<Key,std::vector<Word>> owners;
    std::map<Key,Key> neighbors;
    for(auto i=0u;i<seed.faces.size();++i) {
        const auto& v=seed.faces[i].ids;
        for(auto j=0u;j<v.size();++j) {
            const auto next=v[(j+1u)%v.size()];
            owners[Edge(v[j],next)].push_back(i);
            neighbors[{i,v[j]}]={v[(j+v.size()-1u)%v.size()],next};
        }
    }
    std::map<Key,Key> forward,backward;
    for(const auto& [corner,pair]:neighbors) {
        for(auto reverse:{false,true}) {
            const auto edge=Edge(corner.second,reverse?pair.second:pair.first);
            const auto& adjacent=owners.at(edge);
            if(adjacent.size()!=2u)return false;
            if(!seed.creases.count(edge)) (reverse?backward:forward)[corner]=
                {adjacent[0]==corner.first?adjacent[1]:adjacent[0],corner.second};
        }
    }
    for(const auto& [corner,_]:neighbors) {
        if(units.count(corner))continue;
        auto first=corner;
        std::set<Key> seen{first};
        while(backward.count(first)&&backward.at(first)!=corner) {
            first=backward.at(first);
            if(!seen.insert(first).second)return false;
        }
        std::vector<Key> ordered{first};
        while(forward.count(ordered.back())&&forward.at(ordered.back())!=first) {
            ordered.push_back(forward.at(ordered.back()));
            if(ordered.size()>seed.faces.size())return false;
        }
        std::vector<Key> pairs;
        for(const auto& key:ordered) {
            const auto [a,b]=neighbors.at(key);pairs.emplace_back(b,a);
        }
        V n{};
        if(!Fan(seed,corner.second,pairs,n))return false;
        for(const auto& key:ordered)units[key]=n;
    }
    return true;
}

float Cylindrical(float x,float z) {
    const auto ax=std::abs(x),az=std::abs(z);
    if(Q(double(Q(double(ax)*ax))+Q(double(az)*az))<=0x1p-36f)return std::numeric_limits<float>::infinity();
    const auto t=Q(double((std::min)(ax,az))/(std::max)(ax,az));
    const auto changed=t>.5f;
    const auto r=changed?Q(double(Q(double(t)-1.0))/Q(double(t)+1.0)):t;
    const auto square=Q(double(r)*r);
    auto p=Float(0xbd579436u);
    for(const auto word:{0x3d70f0f1u,0xbd888889u,0x3d9d89d9u,0xbdba2e8cu,0x3de38e39u,0xbe124925u,0x3e4ccccdu,0xbeaaaaabu,0x3f800000u})
        p=Q(double(Float(word))+Q(double(square)*p));
    auto angle=Q(double(r)*p);
    if(changed)angle=Q(double(Float(0x3f490fdbu))+angle);
    auto unit=Q(double(angle)/Float(0x40c90fdbu));
    if(ax>az)unit=Q(.25-double(unit));
    if(std::signbit(z))return std::signbit(x)?Q(1.0-double(unit)):unit;
    return std::signbit(x)?Q(.5+double(unit)):Q(.5-double(unit));
}

struct Step {
    Word tag=0u,mask=0u,count=0u;
    std::array<float,9u> srt{};
    float offset=0.0f;
};

bool ApplyStep(Seed& seed,const Step& step) {
    const auto tag=step.tag;
    if(tag==7u) {
        for(auto i=0u;i<seed.positions.size();++i) {
            bool inside=true;
            for(auto k=0u;k<3u;++k)
                inside=inside&&std::abs(Q(double(seed.positions[i][k])-step.srt[k]))<=Q(.5*step.srt[k+3u]);
            seed.masks[i]=inside?1u:0u;
        }
        for(auto& face:seed.faces)face.mask=std::all_of(face.ids.begin(),face.ids.end(),
            [&](auto i){return seed.masks[i]!=0u;})?1u:0u;
        return true;
    }
    if(tag==8u)return Crease(seed,step.srt[0]);
    const auto transform=Transform(step.srt);
    if(tag==0u)return ApplyTransform(seed,transform,step.mask);
    for(auto& face:seed.faces) {
        if(tag==3u && step.mask && !(step.mask&face.mask))continue;
        V normal{};
        Word first=0u,second=0u;
        float first_sign=1.0f,second_sign=1.0f;
        if(tag==3u) {
            normal=Normal(seed,face);
            const auto abs=V{std::abs(normal[0]),std::abs(normal[1]),std::abs(normal[2])};
            const Word axis=abs[0]>=abs[1]&&abs[0]>=abs[2]?0u:abs[1]>=abs[2]?1u:2u;
            if(!normal[axis])return false;
            const auto sign=normal[axis]>0?1.0f:-1.0f;
            first=axis==0u?2u:0u; second=axis==1u?2u:1u;
            first_sign=axis==0u?sign:axis==1u?1.0f:-sign; second_sign=axis==1u?-sign:-1.0f;
        }
        for(auto k=0u;k<face.ids.size();++k) {
            const auto vertex=face.ids[k];const auto& p=seed.positions[vertex];
            V q{};
            if(tag==3u) {
                auto selected = [&](Word axis,float sign) {
                    return Q(double(Dot(p,{sign*transform.rows[0][axis],sign*transform.rows[1][axis],sign*transform.rows[2][axis]}))+
                        sign*transform.translation[axis]);
                };
                q={selected(first,first_sign),selected(second,second_sign),0};
            }else if(tag==4u) {
                const auto t=Apply(p,transform);q={Cylindrical(t[0],t[2]),-t[1],0};
            }else {
                if(step.mask&&!(step.mask&seed.masks[vertex]))continue;
                q=Apply(tag==1u?face.uv[k]:p,transform);
            }
            if(!Bounded(q,4096.0f))return false;
            face.uv[k]=q;
        }
    }
    return true;
}

void SplitFans(Seed& seed) {
    std::vector<Face> faces;
    for(const auto& face:seed.faces) {
        if(face.center==0xffffffffu) {
            faces.push_back(face);
            continue;
        }
        V average{};const auto scale=Q(1.0/face.ids.size());
        for(const auto& uv:face.uv)for(auto i=0u;i<3u;++i)
            average[i]=Q(double(average[i])+Q(double(uv[i])*scale));
        for(auto j=0u;j<face.ids.size();++j) {
            const auto k=(j+1u)%face.ids.size();
            faces.push_back({{face.center,face.ids[j],face.ids[k]},{average,face.uv[j],face.uv[k]},face.mask});
        }
    }
    seed.faces=std::move(faces);
}

bool Geometry(const ParameterRecord& p,const RetainedV12Shape& shape,Word ordinal,bool& factored,double& radius,
              const ParameterRecord* table=nullptr) {
    const auto& expected=shape.geometry[ordinal];
    const auto& bytes=p.value;
    const auto word=[&](auto n){return ReadU32(bytes.data()+4u*n);};
    if(bytes.size()<48u||word(0)!=0x31475052u||word(1)!=1u||word(2)!=shape.window.table||word(3)!=ordinal||
        word(4)!=expected.material||word(5)!=expected.source_pass||word(6)!=expected.primitives||
        word(7)!=expected.vertices/3u||word(9)!=expected.placements||word(10)!=bytes.size()||word(11))return false;
    const auto size=bytes.size()/4u;
    const auto parts=word(6u);
    std::size_t at=12u;
    std::uint64_t total=0u,view=0u,placements=0u;
    std::vector<rgt1::PartAuthority> table_parts;
    std::array<std::vector<std::uint8_t>,rgt1::kMaxParts> arities{},valences{};
    if(table) {
        if(parts>rgt1::kMaxParts)return false;
        table_parts.reserve(parts);
    }
    for(auto i=0u;i<parts;++i) {
        if(at+8u>size)return false;
        const auto kind=word(at),steps=word(at+1u),a=word(at+2u),b=word(at+3u);
        if(steps>16u||at+8u+14u*steps>size||word(at+7u))return false;
        Seed seed;
        Word triangles=0u;
        if(kind==0u) {
            if(a<3u||a>32u||b>1u||!Zero(word,at+4u,3u))return false;
            seed=Cylinder(a,b!=0u);triangles=a==3u?8u:4u*a;
        }else if(kind==1u) {
            // Bound cells before building topology, without multiplying untrusted words.
            if(a<3u||a>64u||b<3u||b>1024u/a||!Values(word,at+4u,2u,0,8)||!Values(word,at+6u,1u,0,1))return false;
            const auto outer=Float(word(at+4u)),inner=Float(word(at+5u));
            if(inner<0x1p-12f||double(outer)-inner<0x1p-12)return false;
            seed=Torus(a,b,outer,inner,Float(word(at+6u)));triangles=2u*a*b;
        }else if(kind==2u) {
            if(a>15u||!Zero(word,at+3u,4u))return false;
            seed=Box(a);triangles=12u;
        }else if(kind==4u) {
            if(a<8u||a>32u||b<4u||b>24u||!Zero(word,at+4u,3u)||!Sphere(a,b,seed))return false;
            triangles=2u*a*(b+1u);
        }else return false;
        if(table) {
            auto& counts=valences[i];
            counts.resize(seed.positions.size());
            auto add=[&](Word vertex) {
                if(vertex>=counts.size()||counts[vertex]>=32u)return false;
                ++counts[vertex];
                return true;
            };
            for(const auto& face:seed.faces) {
                if(face.ids.size()<3u||face.ids.size()>32u)return false;
                arities[i].push_back(static_cast<std::uint8_t>(face.ids.size()));
                if(face.center==0xffffffffu) {
                    for(auto v:face.ids)if(!add(v))return false;
                }else {
                    for(std::size_t j=0u;j<face.ids.size();++j)
                        if(!add(face.center)||!add(face.ids[j])||!add(face.ids[(j+1u)%face.ids.size()]))return false;
                }
            }
            table_parts.push_back({kind,a,b,arities[i],counts});
        }
        at+=8u;
        std::vector<Step> suffix;
        Word factors=0u, prefix=0u;
        std::uint64_t expanded=1u;
        bool received_offset=false;
        for(auto j=0u;j<steps;++j,at+=14u) {
            const auto tag=word(at),mask=word(at+1u),width=word(at+2u);
            constexpr Word sizes[]{9u,9u,9u,9u,9u,11u,11u,6u,1u};
            if(tag>=std::size(sizes)||width!=sizes[tag]||!Zero(word,at+3u+width,11u-width)||
                (tag<=4u?mask>1u:mask!=0u))return false;
            Step step;step.tag=tag;step.mask=mask;
            if(tag<=6u) {
                if(!Srt(word,at+3u,tag==3u?0x1p-27f:0x1p-12f,64,128))return false;
                step.srt=SrtValues(word,at+3u);
                if(tag>=5u) {
                    step.count=word(at+12u);
                    if(!step.count||step.count>32u||++factors>8u||
                        (tag==6u?!Values(word,at+13u,1u,0,1):word(at+13u)!=0u)) return false;
                    step.offset=Float(word(at+13u));
                    expanded*=step.count;
                    if(expanded>2048u||expanded*triangles>131072u)return false;
                    if(tag==6u){if(factors!=1u||parts!=1u)return false;received_offset=true;}
                }
            }else if(tag==7u) {
                if(!Values(word,at+3u,3u,-128,128)||!Values(word,at+6u,3u,0,256))return false;
                for(auto k=0u;k<6u;++k)step.srt[k]=Float(word(at+3u+k));
            }else {
                if(!Values(word,at+3u,1u,0,1))return false;
                step.srt[0]=Float(word(at+3u));
            }
            if(factors) {
                if(mask||(tag!=0u&&tag<5u)||tag>6u||(received_offset&&tag==5u))return false;
                suffix.push_back(step);
            }else if(++prefix>8u||!ApplyStep(seed,step))return false;
        }
        const auto stored=received_offset?triangles:expanded*triangles;
        if(total+stored>expected.vertices/3u||view+expanded*triangles>word(8)||placements+expanded>expected.placements)return false;
        total+=stored;view+=expanded*triangles;placements+=expanded;
        factored=factored||(received_offset&&(!table||expanded>1u));
        double ignored=0;
        if(!CheckFaces(seed,ignored))return false;
        SplitFans(seed);
        std::vector<std::vector<Affine>> prefix_matrices;
        for(const auto& step:suffix) {
            if(!step.count) {prefix_matrices.push_back({Transform(step.srt)});continue;}
            const auto t=Transform(step.srt);
            auto acc=Transform({1,1,1,0,0,0,0,0,0});
            std::vector<Affine> matrices;
            for(auto j=0u;j<step.count;++j) {
                for(const auto& row:acc.rows)if(!Bounded(row,128.0f))return false;
                if(!Bounded(acc.translation,128.0f))return false;
                matrices.push_back(acc);
                if(j+1u<step.count)acc=Compose(acc,t);
            }
            prefix_matrices.push_back(std::move(matrices));
        }
        std::map<std::pair<Word,Word>,V> seed_normals;
        if(received_offset&&!Normals(seed,seed_normals))return false;
        for(auto instance=0u;instance<expanded;++instance) {
            if(received_offset) {
                const auto distance=Q(double(instance)*suffix.front().offset);
                for(auto f=0u;f<seed.faces.size();++f) {
                    std::vector<V> points;
                    for(const auto vertex:seed.faces[f].ids) {
                        auto position=seed.positions[vertex];
                        const auto& n=seed_normals.at({f,vertex});
                        for(auto k=0u;k<3u;++k)position[k]=Q(double(position[k])+Q(double(n[k])*distance));
                        position=Apply(position,prefix_matrices[0][instance]);
                        if(!Bounded(position,128.0f))return false;
                        for(auto j=1u;j<prefix_matrices.size();++j) {
                            position=Apply(position,prefix_matrices[j].front());
                            if(!Bounded(position,128.0f))return false;
                        }
                        points.push_back(position);
                        radius=(std::max)(radius,filmwire::VectorNorm3(double(position[0]),double(position[1]),double(position[2])));
                    }
                    for(auto j=1u;j+1u<points.size();++j)
                        if(!FiniteTriangle(points[0],points[j],points[j+1u]))return false;
                }
            }else {
                auto placed=seed;
                std::uint64_t prefix_count=1u;
                for(const auto& matrices:prefix_matrices) {
                    if(!ApplyTransform(placed,matrices[(instance/prefix_count)%matrices.size()],0u))return false;
                    prefix_count*=matrices.size();
                }
                std::map<std::pair<Word,Word>,V> normals;
                if(!CheckFaces(placed,radius)||!Normals(placed,normals))return false;
            }
        }
    }
    if(at!=size||total!=word(7)||view!=word(8)||placements!=word(9)||radius>128.0)return false;
    if(!table)return true;
    Sha256 sha;
    constexpr std::array<std::uint8_t,4u> zero{};
    sha.Update(bytes.data(),8u);
    sha.Update(zero.data(),zero.size());
    sha.Update(bytes.data()+12u,bytes.size()-12u);
    const rgt1::Authority authority{shape.window.table,ordinal,p.parameter_id,sha.Final(),table_parts};
    return rgt1::Validate(table->value,authority)==rgt1::Error::None;
}


constexpr std::array<std::array<Word,3u>,24u> kShellPositionSeeds{{
    {0x3f000000u, 0xbeffffffu, 0xbf000000u},
    {0x3f000000u, 0x3f000000u, 0xbf000000u},
    {0xbf000001u, 0x3efffffcu, 0xbf000000u},
    {0xbf000001u, 0xbefffffdu, 0xbf000000u},
    {0x3f000000u, 0xbeffffffu, 0x3f000000u},
    {0x3f000000u, 0x3f000000u, 0x3f000000u},
    {0xbf000001u, 0x3efffffcu, 0x3f000000u},
    {0xbf000001u, 0xbefffffdu, 0x3f000000u},
    {0xbf000001u, 0x3efffffcu, 0xbf000000u},
    {0xbf000001u, 0xbefffffdu, 0xbf000000u},
    {0xbf000001u, 0xbefffffdu, 0x3f000000u},
    {0xbf000001u, 0x3efffffcu, 0x3f000000u},
    {0x3f000000u, 0xbeffffffu, 0xbf000000u},
    {0x3f000000u, 0x3f000000u, 0xbf000000u},
    {0x3f000000u, 0x3f000000u, 0x3f000000u},
    {0x3f000000u, 0xbeffffffu, 0x3f000000u},
    {0xbf000001u, 0xbefffffdu, 0xbf000000u},
    {0x3f000000u, 0xbeffffffu, 0xbf000000u},
    {0x3f000000u, 0xbeffffffu, 0x3f000000u},
    {0xbf000001u, 0xbefffffdu, 0x3f000000u},
    {0x3f000000u, 0x3f000000u, 0xbf000000u},
    {0xbf000001u, 0x3efffffcu, 0xbf000000u},
    {0xbf000001u, 0x3efffffcu, 0x3f000000u},
    {0x3f000000u, 0x3f000000u, 0x3f000000u},
}};

bool ShellPositions(Word levels,std::vector<V>& positions) {
    for(const auto seed:kShellPositionSeeds)positions.push_back({Float(seed[0]),Float(seed[1]),Float(seed[2])});
    const auto& canonical=shellwire::Canonical(levels);
    if(!canonical.valid)return false;
    for(const auto& level:canonical.levels) {
        const auto count=level[2],first=level[4];
        std::vector<V> output;
        for(auto i=0u;i<count;++i) {
            const auto& row=canonical.stencils[first+i];
            V value{};
            for(auto k=0u;k<3u;++k) {
                auto source=[&](auto j){return positions[row[2u+j]][k];};
                auto face=[&](auto at) {
                    float sum=0;
                    for(auto j=0u;j<4u;++j)sum=Q(double(sum)+source(at+j));
                    return Q(double(sum)*.25);
                };
                if(row[0]==1u)value[k]=face(0u);
                else if(row[0]==2u||row[0]==3u) {
                    const auto w1=row[0]==2u?Float(0x3de38e39u):.0625f;
                    const auto w2=row[0]==2u?Float(0x3eaaaaaau):.5f;
                    auto acc=Q(double(source(0u))*w2);
                    for(auto j=1u;j<row[1];j+=5u) {
                        acc=Q(double(acc)+Q(double(source(j))*w1));
                        acc=Q(double(acc)+Q(double(face(j+1u))*w1));
                    }
                    value[k]=acc;
                } else if(row[0]==4u) {
                    value[k]=Q(double(Q(double(Q(double(source(0u))+source(1u)))*.25))+
                               Q(double(Q(double(face(2u))+face(6u)))*.25));
                }else if(row[0]==5u)value[k]=source(0u);
                else if(row[0]==6u)value[k]=Q(double(Q(double(source(0u))+source(1u)))*.5);
                else return false;
            }
            output.push_back(value);
        }
        positions=std::move(output);
    }
    return true;
}

// The flat normal stored by ShellEmit uses the emitted fan's own diagonal.
constexpr std::array<Word,4> ShellFan(const std::array<Word,4>& face,Word kind) {
    if(kind==5u)return {face[1],face[0],face[3],face[2]};
    return face;
}
static_assert(ShellFan({0,1,2,3},3u)==std::array<Word,4>{0,1,2,3});
static_assert(ShellFan({0,1,2,3},5u)==std::array<Word,4>{1,0,3,2});

bool Shell(const ParameterRecord& p,const RetainedV12Shape& shape,Word ordinal,Word& levels,Word& aliases,
           double& radius,double& stability) {
    const auto& expected=shape.geometry[ordinal];
    const auto word=[&](auto n){return ReadU32(p.value.data()+4u*n);};
    shellwire::Shape packet;
    Affine transform=Transform({1,1,1,0,0,0,0,0,0});
    if(expected.version==3u) {
        if(!shellwire::Decode(p.value,packet)||packet.ordinal!=ordinal)return false;
    }else {
        if(p.value.size()<100u||word(0)!=0x32485352u||word(3)!=ordinal||word(13)*4ull!=p.value.size()||
            word(14)+9u!=word(13)||word(8)!=0x3f800000u||word(9)!=0x3f800000u||
            !Srt(word,word(14),0x1p-12f,64,128))return false;
        transform=Transform(SrtValues(word,word(14)));
        auto adapted=p.value;
        adapted.resize(adapted.size()-36u);
        auto set=[&](auto at,auto bits){for(auto j=0u;j<4u;++j)adapted[4u*at+j]=static_cast<std::uint8_t>(bits>>(8u*j));};
        set(0u,0x31485352u);set(3u,0u);set(13u,word(14));set(14u,0u);
        if(!shellwire::Decode(adapted,packet))return false;
    }
    if(packet.owner!=shape.window.table||packet.material!=expected.material||3u*packet.triangles!=expected.vertices)return false;
    levels=packet.levels;aliases=packet.aliases;
    std::vector<V> positions;
    if(!ShellPositions(levels,positions))return false;
    for(auto& position:positions) {
        if(expected.version==3u)
            for(auto& v:position)v=Q(double(Q(double(v)*Float(word(8))))*Float(word(9)));
        else position=Apply(position,transform);
        if(!Bounded(position,expected.version==3u?65536.0f:128.0f))return false;
        radius=(std::max)(radius,filmwire::VectorNorm3(double(position[0]),double(position[1]),double(position[2])));
    }
    stability=std::numeric_limits<double>::infinity();
    for(const auto& canonical:shellwire::Canonical(levels).faces) {
        const auto face=ShellFan(canonical,expected.version);
        const auto& a=positions[face[0]],&b=positions[face[1]],&c=positions[face[2]],&d=positions[face[3]];
        if(!FiniteTriangle(a,b,c)||!FiniteTriangle(a,c,d))return false;
        if(expected.version==3u) {
            for(const auto& n : {Cross(Delta(b,a),Delta(c,a)),Cross(Delta(c,a),Delta(d,a))}) {
                const auto length=filmwire::VectorNorm3(double(n[0]),double(n[1]),double(n[2]));
                stability=(std::min)(stability,std::abs(double(Dot(a,n)))/length);
            }
        }
    }
    return true;
}
} // namespace retained_v12_detail
