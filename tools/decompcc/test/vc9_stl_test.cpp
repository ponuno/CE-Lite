#include <map>
#include <string>
#include <vector>
#include <stdexcept>
#include <stdio.h>
#include <stdlib.h>
#define CHECK_RET(c) do { if (!(c)) return -1000; } while (0)
#define CHECK(c) do { if (!(c)) { printf("FAIL line %d: %s\n", __LINE__, #c); return 1; } } while (0)
int main() {
  srand(1);
  // map: random inserts, ordering, lookup, duplicates
  std::map<std::string, std::string> m;
  std::vector<std::string> keys;
  for (int i = 0; i < 3000; i++) {
    char b[32]; sprintf(b, "key%d", rand() % 1500);
    std::string k(b); std::string v = std::string("v") + k;
    m[k] = v; keys.push_back(k);
  }
  CHECK(m.size() <= 1500 && m.size() > 1000);
  std::string prev; unsigned n = 0;
  for (std::map<std::string, std::string>::iterator it = m.begin(); it != m.end(); ++it, ++n) {
    CHECK(it == m.begin() || prev < it->first);
    CHECK(it->second == std::string("v") + it->first);
    prev = it->first;
  }
  CHECK(n == m.size());
  for (unsigned i = 0; i < keys.size(); i++) CHECK(m.find(keys[i]) != m.end());
  CHECK(m.find("nokey") == m.end());
  // reverse iteration
  std::map<std::string, std::string>::iterator it = m.end(); n = 0;
  while (it != m.begin()) { --it; n++; }
  CHECK(n == m.size());
  // lower_bound
  std::map<std::string, std::string>::iterator lb = m.lower_bound("key5");
  CHECK(lb != m.end() && !(lb->first < std::string("key5")));
  // red-black invariants: black height equal, no red-red
  // (checked through depth bound: height <= 2*log2(n+1))
  // vector
  std::vector<int> v;
  for (int i = 0; i < 5000; i++) v.push_back(i);
  CHECK(v.size() == 5000);
  v.insert(v.begin() + 10, 3, -1);
  CHECK(v[9] == 9 && v[10] == -1 && v[12] == -1 && v[13] == 10 && v.size() == 5003);
  v.erase(v.begin() + 10, v.begin() + 13);
  CHECK(v.size() == 5000 && v[10] == 10);
  v.erase(v.begin());
  CHECK(v[0] == 1 && v.size() == 4999);
  v.resize(10); CHECK(v.size() == 10 && v[9] == 10);
  v.resize(20); CHECK(v.size() == 20 && v[19] == 0);
  std::vector<int> w(v); CHECK(w.size() == 20 && w[9] == 10); w.push_back(7); CHECK(v.size() == 20);
  v = w; CHECK(v.size() == 21 && v[20] == 7);
  std::vector<std::string> sv;
  for (int i = 0; i < 100; i++) { char b[16]; sprintf(b, "s%d", i); sv.push_back(b); }
  sv.insert(sv.begin() + 5, std::string("inserted-long-string-over-16-chars"));
  CHECK(sv[5] == "inserted-long-string-over-16-chars" && sv[6] == "s5" && sv.size() == 101);
  // string
  std::string s("hello"); s += " world"; CHECK(s == "hello world" && s.size() == 11);
  s.append(" and a much longer tail to force a heap allocation"); CHECK(s.size() > 16 && s.find("tail") != std::string::npos);
  CHECK(s.substr(6, 5) == "world"); CHECK(s.rfind('o') != std::string::npos);
  s.erase(5); CHECK(s == "hello"); s.assign(3, 'x'); CHECK(s == "xxx");
  std::string t = s; t += "y"; CHECK(t == "xxxy" && s == "xxx" && s < t);
  try { std::vector<int> big; big.insert(big.begin(), (size_t)-1, 0); CHECK(false); } catch (std::length_error&) {}
  try { std::string e; e.at(3); CHECK(false); } catch (std::out_of_range&) {}
  struct M : std::map<int, int> {
    int bh(_Nodeptr p, int& maxd, int d) { if (p->_Isnil) { if (d > maxd) maxd = d; return 1; }
      if (p->_Color == 0) { CHECK_RET(!(p->_Left->_Color == 0 && !p->_Left->_Isnil) && !(p->_Right->_Color == 0 && !p->_Right->_Isnil)); }
      int l = bh(p->_Left, maxd, d + 1), r = bh(p->_Right, maxd, d + 1); CHECK_RET(l == r && l > 0); return l + (p->_Color == 1); }
    bool ok(int& maxd) { maxd = 0; return _Myhead->_Parent->_Color == 1 && bh(_Myhead->_Parent, maxd, 0) > 0; }
  };
  M mm; for (int i = 0; i < 100000; i++) mm[(i * 7919) % 100003] = i; int md; CHECK(mm.ok(md) && md <= 40 && mm.size() == 100000);
  for (int i = 0; i < 20000; i++) mm[i] = i; CHECK(mm.ok(md));
  printf("all ok\n");
  return 0;
}
