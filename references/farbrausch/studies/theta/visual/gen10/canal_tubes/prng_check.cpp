#include <cstdint>
#include <cstdio>
#include <cstring>
int main(){for(uint32_t s=0;s<5;s++){
 uint32_t seed=(s+s*31743u)^(s<<23u), product=seed*121u;
 int32_t signed_product;std::memcpy(&signed_product,&product,4);
 uint32_t initial=seed+seed*17u+product+uint32_t(signed_product/17),state=initial;
 auto step=[&](){state=state*214013u+2531011u;uint32_t a=state;state=state*214013u+2531011u;return ((state>>10)&65535u)|((a<<6)&0xffff0000u);};
 for(int i=0;i<4;i++){if(i)state^=initial;step();}
 for(int j=0;j<1410;j++)std::printf("%08x\n",step());
}}
