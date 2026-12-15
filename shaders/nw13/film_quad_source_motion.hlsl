#ifndef NW_SOURCE_EULER_POLYNOMIAL
#define NW_SOURCE_EULER_POLYNOMIAL 1
// Ordered source release and Euler controls for NQF2 only.
float fractureSourceSin(float position,float signValue){
    precise float square=position*position;
    precise float result=-1.854219680e-4*square+8.314273770e-3;
    result=result*square-1.666585317e-1;
    return (result*square+1.0)*asfloat((asuint(position)&0x7fffffffu)|(asuint(signValue)&0x80000000u));
}
void fractureSourceSinCos(float angle,out float sn,out float cs){
    precise float turns=trunc(angle*0.15915493667125701904296875)-(angle<0.0?1.0:0.0);
    precise float reduced=angle-turns*6.283185482025146484375;
    precise float pivot=3.1415927410125732421875-reduced;
    precise float magnitude=abs(pivot);
    precise float first=min(magnitude,3.1415927410125732421875-magnitude);
    precise float second=1.57079637050628662109375-first;
    sn=fractureSourceSin(first,pivot);
    cs=fractureSourceSin(second,magnitude<1.57079637050628662109375?-1.0:1.0);
}
#endif
