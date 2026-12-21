#include "m2_imu_scale.h"
#include <cassert>
#include <cstdio>
#include <initializer_list>

using namespace imu_scale;

template<class A, class B> bool same(A a, B b) {
    return a.x == b.x && a.y == b.y && a.z == b.z;
}

template<int V> Input base() {
    Input x{};
    x.version = V;
    x.driver_counts = Range<V>::counts;
    x.healthy = true;
    x.acc[2] = -x.driver_counts;
    x.sample = 15000;
    x.imu = 10000;
    return x;
}

void advance(Input& x) {
    x.sample += 10000;
    x.imu += 10000;
    ++x.seq;
}

template<int V> void reject(Input x) {
    Session<V> s;
    auto good = base<V>();
    assert(s.step(good, good.sample));
    auto before = s.entry.filter;
    advance(x);
    assert(!s.step(x, x.sample) && s.entry.error == 8);
    assert(same(before.g, s.entry.filter.g) && same(before.w, s.entry.filter.w));
    advance(good);
    assert(!s.step(good, good.sample));
}

template<int V> void boundaries() {
    auto x = base<V>();
    for (int v : {1, 5-V, 4, 258}) {
        auto bad = x;
        bad.version = v;
        reject<V>(bad);
    }
    auto bad = x;
    bad.driver_counts = Range<5-V>::counts;
    reject<V>(bad);
    bad = x;
    bad.acc[2] = 0;
    reject<V>(bad);
    for (int i=0; i<6; ++i) {
        for (int raw : {-32769, -32768, 32767, 32768}) {
            bad = x;
            (i<3 ? bad.acc[i] : bad.gyro[i-3]) = raw;
            reject<V>(bad);
        }
    }
    for (int count : {-32767, 32766, -16384, 16384}) {
        Session<V> s;
        auto high = x;
        high.acc[2] = count;
        high.acc[0] = 2048;
        assert(s.step(high, high.sample));
        assert(s.entry.acc[2] == count);
        auto a = m2local::V{2048.f,0.f,float(count)} * (9.8f/x.driver_counts) + m2local::accOffset;
        assert(same(s.entry.filter.g, a*(1.f/a.norm())));
    }
    Session<V> repeated;
    assert(repeated.step(x,x.sample));
    ++x.seq;
    x.sample += 5000;
    assert(repeated.step(x,x.sample) && !repeated.entry.back(0).fresh);
    ++x.seq;
    x.sample += 5000;
    assert(!repeated.step(x,x.sample) && repeated.entry.error==3);
}

void axes() {
    for (int axis=0; axis<3; ++axis) for (int sign : {-1, 1}) {
        Session<2> old;
        Session<3> next;
        auto a = base<2>(), b = base<3>();
        for (int i=0; i<=100; ++i) {
            if (i) {
                a.acc[2] = b.acc[2] = 0;
                a.acc[axis] = sign * 16384;
                b.acc[axis] = sign * 4096;
            }
            a.gyro[0] = b.gyro[0] = 32;
            a.gyro[1] = b.gyro[1] = -64;
            assert(old.step(a,a.sample) && next.step(b,b.sample));
            assert(same(old.entry.filter.g,next.entry.filter.g));
            assert(same(old.entry.filter.w,next.entry.filter.w));
            assert(same(next.entry.filter.w, m2local::V{1,-2,0} + m2local::gyroOffset));
            assert(int(old.entry.result)==int(next.entry.result));
            advance(a);
            advance(b);
        }
    }
}

void gain_test() {
    Session<2> legacy;
    Session<3> wide;
    auto x = base<2>(), y = base<3>();
    assert(legacy.step(x,x.sample) && wide.step(y,y.sample));
    x.acc[2] = y.acc[2] = 0;
    x.acc[0] = y.acc[0] = 4096; // Native 0.25 g versus native 1 g.
    for (int i=0;i<100;++i) {
        advance(x);
        advance(y);
        assert(legacy.step(x,x.sample) && wide.step(y,y.sample));
    }
    assert(legacy.entry.filter.g.x==0.f && wide.entry.filter.g.x>.99f);
    printf("zero bias +4096 after 100 steps: v2 gx=%.6f v3 gx=%.6f\n",
           legacy.entry.filter.g.x,wide.entry.filter.g.x);
}

void replay() {
    Session<2> old;
    Session<3> next;
    m2local::Entry reference;
    int rows=0, differences=0;
    float peak=0;
    auto x=base<2>();
    while (scanf("%u%u%u",&x.seq,&x.sample,&x.imu)==3) {
        for (auto& val:x.acc) assert(scanf("%d",&val)==1);
        for (auto& val:x.gyro) assert(scanf("%d",&val)==1);
        for (auto& val:x.q) assert(scanf("%f",&val)==1);
        m2local::Frame f{};
        f.seq=x.seq; f.sample=x.sample; f.imu=x.imu; f.healthy=true;
        memcpy(f.q,x.q,sizeof f.q);
        for (int i=0;i<3;++i) {f.acc[i]=x.acc[i]; f.gyro[i]=x.gyro[i];}
        reference.sample(f);
        reference.finish(x.sample);
        assert(old.step(x,x.sample));
        assert(!reference.error && reference.result==int(old.entry.result));
        assert(same(reference.filter.g,old.entry.filter.g));
        assert(same(reference.filter.w,old.entry.filter.w));
        auto y=x;
        y.version=3; y.driver_counts=4096;
        for (auto& val:y.acc) val=lrintf(val/4.f);
        assert(next.step(y,y.sample));
        auto a=reference.filter.g;
        auto b=next.entry.filter.g;
        peak=fmaxf(peak,m2local::V{a.x-b.x,a.y-b.y,a.z-b.z}.norm());
        differences += int(next.entry.result)!=int(reference.result);
        ++rows;
    }
    assert(rows==4277);
    printf("yaw01 rows=%d v2 mismatches=0 requantized_v3 state_differences=%d max_gravity_L2=%.9g\n",rows,differences,peak);
}

int main(int argc, char**) {
    boundaries<2>();
    boundaries<3>();
    axes();
    puts("606 signed axis steps, 60 invalid cases, 8 range cases, repeated clocks passed");
    if (argc>1) replay(); else gain_test();
}
