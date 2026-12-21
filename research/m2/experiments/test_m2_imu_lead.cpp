#include "m2_imu_lead.h"
#include <cassert>
#include <limits>

int main() {
    float out[3]{};
    const float x[3]{1.f, -2.f, 3.f}, zero[3]{};
    m2band::Lead a;
    assert(a.update(UINT32_MAX-4999, x, out));
    assert(out[0]==1 && out[1]==-2 && out[2]==3);
    assert(a.update(0, zero, out) && a.update(5000, zero, out));
    for (int j=0; j<3; ++j)
        assert(std::abs(out[j]-x[j]*m2band::Lead::pole)<1.e-6);
    assert(a.update(25000, zero, out));
    assert(!a.update(25000, zero, out));
    assert(!a.update(35000, x, out));
    m2band::Lead b;
    assert(b.update(0, x, out));
    assert(!b.update(20001, zero, out));
    assert(!b.update(10000, x, out));
    m2band::Lead c;
    float bad[3]{0,1,std::numeric_limits<float>::quiet_NaN()};
    assert(!c.update(5000,bad,out) && !c.update(10000,zero,out));
}
