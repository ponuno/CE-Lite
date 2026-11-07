// A small Dinkumware-VC9 (VS2008) compatible subset of the C++ standard library for the decompilation units that
// include the real <vector>, <string>, <map>, <stdexcept>, <memory> (5 units). Only the data layout has to match the
// exe (sizeof/offsets of vector, string, the container base, iterators, tree nodes). The code is our own and
// compact. What is not implemented is not declared, so a unit that needs it fails to compile instead of
// misbehaving. Searched after include/, so it never changes a unit that compiles without it.
#pragma once
#include <stddef.h>
#include <string.h>
#include <new>

#define _STD ::std::
#define _STDEXT ::stdext::
#define _TRY_BEGIN try {
#define _CATCH(x) } catch (x) {
#define _CATCH_ALL } catch (...) {
#define _CATCH_END }
#define _RERAISE throw
#define _THROW(x, y) throw x(y)
#define _THROW0() throw()
#define _VEC_ITER_BASE(it) (it)._Myptr

namespace std {

// ---- allocator and construction helpers ---------------------------------------------------------------------
template <class T> inline T* _Allocate(size_t _Count, T*)
{
    if (_Count == 0)
        ;
    else if (((size_t)(-1) / _Count) < sizeof(T))
        return 0;
    return (T*)::operator new(_Count * sizeof(T));
}
template <class T1, class T2> inline void _Construct(T1* _Ptr, const T2& _Val)
{
    void* _Vptr = _Ptr;
    ::new (_Vptr) T1(_Val);
}
template <class T> inline void _Destroy(T* _Ptr)
{
    _Ptr->~T();
}
template <class T> struct _Allocator_base
{
    typedef T value_type;
};
template <class T> class allocator : public _Allocator_base<T>
{
  public:
    typedef T value_type;
    typedef T* pointer;
    typedef const T* const_pointer;
    typedef T& reference;
    typedef const T& const_reference;
    typedef size_t size_type;
    typedef int difference_type;
    template <class U> struct rebind
    {
        typedef allocator<U> other;
    };
    allocator() throw() {}
    allocator(const allocator&) throw() {}
    template <class U> allocator(const allocator<U>&) throw() {}
    pointer address(reference _Val) const { return &_Val; }
    const_pointer address(const_reference _Val) const { return &_Val; }
    void deallocate(pointer _Ptr, size_type) { ::operator delete(_Ptr); }
    pointer allocate(size_type _Count) { return _Allocate(_Count, (pointer)0); }
    pointer allocate(size_type _Count, const void*) { return _Allocate(_Count, (pointer)0); }
    void construct(pointer _Ptr, const T& _Val) { _Construct(_Ptr, _Val); }
    void destroy(pointer _Ptr) { _Destroy(_Ptr); }
    size_t max_size() const throw()
    {
        size_t _Count = (size_t)(-1) / sizeof(T);
        return 0 < _Count ? _Count : 1;
    }
};
template <> class allocator<void>
{
  public:
    typedef void value_type;
    typedef void* pointer;
    typedef const void* const_pointer;
    template <class U> struct rebind
    {
        typedef allocator<U> other;
    };
    allocator() throw() {}
    allocator(const allocator&) throw() {}
    template <class U> allocator(const allocator<U>&) throw() {}
};
template <class T, class U> inline bool operator==(const allocator<T>&, const allocator<U>&) throw() { return true; }
template <class T, class U> inline bool operator!=(const allocator<T>&, const allocator<U>&) throw() { return false; }

template <class T, class A> inline void _Destroy_range(T* _First, T* _Last, A& _Al)
{
    for (; _First != _Last; ++_First)
        _Al.destroy(_First);
}

// ---- utility, functional, algorithm -------------------------------------------------------------------------
template <class T1, class T2> struct pair
{
    typedef T1 first_type;
    typedef T2 second_type;
    pair() : first(T1()), second(T2()) {}
    pair(const T1& _Val1, const T2& _Val2) : first(_Val1), second(_Val2) {}
    template <class U1, class U2> pair(const pair<U1, U2>& _Right) : first(_Right.first), second(_Right.second) {}
    T1 first;
    T2 second;
};
template <class T1, class T2> inline bool operator==(const pair<T1, T2>& a, const pair<T1, T2>& b)
{
    return a.first == b.first && a.second == b.second;
}
template <class T1, class T2> inline pair<T1, T2> make_pair(T1 a, T2 b) { return pair<T1, T2>(a, b); }
template <class T> struct less
{
    typedef T first_argument_type;
    typedef T second_argument_type;
    typedef bool result_type;
    bool operator()(const T& a, const T& b) const { return a < b; }
};
template <class T> struct equal_to
{
    bool operator()(const T& a, const T& b) const { return a == b; }
};
template <class T> inline void swap(T& a, T& b)
{
    T t(a);
    a = b;
    b = t;
}
template <class It, class T> inline void fill(It _First, It _Last, const T& _Val)
{
    for (; _First != _Last; ++_First)
        *_First = _Val;
}
template <class It, class Out> inline Out copy(It _First, It _Last, Out _Dest)
{
    for (; _First != _Last; ++_Dest, ++_First)
        *_Dest = *_First;
    return _Dest;
}
template <class It, class Out> inline Out copy_backward(It _First, It _Last, Out _Dest)
{
    while (_First != _Last)
        *--_Dest = *--_Last;
    return _Dest;
}
template <class T> inline const T& (min)(const T& a, const T& b) { return b < a ? b : a; }
template <class T> inline const T& (max)(const T& a, const T& b) { return a < b ? b : a; }
}

namespace stdext {
template <class In, class Fwd, class A> inline Fwd unchecked_uninitialized_copy(In _First, In _Last, Fwd _Dest, A& _Al)
{
    Fwd _Start = _Dest;
    _TRY_BEGIN
    for (; _First != _Last; ++_Dest, ++_First)
        _Al.construct(&*_Dest, *_First);
    _CATCH_ALL
    for (; _Start != _Dest; ++_Start)
        _Al.destroy(&*_Start);
    _RERAISE;
    _CATCH_END
    return _Dest;
}
template <class In, class Fwd, class A> inline Fwd _Unchecked_uninitialized_move(In _First, In _Last, Fwd _Dest, A& _Al)
{
    return unchecked_uninitialized_copy(_First, _Last, _Dest, _Al);
}
template <class Fwd, class T, class A> inline void unchecked_uninitialized_fill_n(Fwd _First, size_t _Count, const T& _Val, A& _Al)
{
    Fwd _Start = _First;
    _TRY_BEGIN
    for (; 0 < _Count; --_Count, ++_First)
        _Al.construct(&*_First, _Val);
    _CATCH_ALL
    for (; _Start != _First; ++_Start)
        _Al.destroy(&*_Start);
    _RERAISE;
    _CATCH_END
}
template <class It, class Out> inline Out _Unchecked_move_backward(It _First, It _Last, Out _Dest)
{
    while (_First != _Last)
        *--_Dest = *--_Last;
    return _Dest;
}
template <class It, class Out> inline Out _Unchecked_move(It _First, It _Last, Out _Dest)
{
    for (; _First != _Last; ++_Dest, ++_First)
        *_Dest = *_First;
    return _Dest;
}
}

namespace std {
// ---- char_traits and basic_string (layout: empty bases, allocator, 16-byte buffer/pointer union, size, reserve = 28 bytes) ----
template <class E> struct char_traits;
template <> struct char_traits<char>
{
    typedef char char_type;
    typedef int int_type;
    static bool eq(const char& a, const char& b) { return a == b; }
    static bool lt(const char& a, const char& b) { return (unsigned char)a < (unsigned char)b; }
    static void assign(char& a, const char& b) { a = b; }
    static char* assign(char* p, size_t n, char c) { return (char*)memset(p, c, n); }
    static size_t length(const char* p) { return ::strlen(p); }
    static int compare(const char* a, const char* b, size_t n) { return ::memcmp(a, b, n); }
    static char* copy(char* d, const char* s, size_t n) { return (char*)::memcpy(d, s, n); }
    static char* move(char* d, const char* s, size_t n) { return (char*)::memmove(d, s, n); }
    static const char* find(const char* p, size_t n, const char& c)
    {
        for (; 0 < n; --n, ++p)
            if (*p == c)
                return p;
        return 0;
    }
};

class _Container_base_secure
{
};
class _String_base : public _Container_base_secure
{
  public:
    static void _Xran();
    static void _Xlen();
};
template <class T, class A> class _String_val : public _String_base
{
  protected:
    typedef typename A::template rebind<T>::other _Alty;
    _String_val(_Alty _Al = _Alty()) : _Alval(_Al) {}

  public:
    _String_val(const _String_val& _Right) : _Alval(_Right._Alval) {}

  protected:
    _Alty _Alval;
};

template <class _Elem, class _Traits = char_traits<_Elem>, class _Ax = allocator<_Elem> >
class basic_string : public _String_val<_Elem, _Ax>
{
  public:
    typedef basic_string<_Elem, _Traits, _Ax> _Myt;
    typedef _String_val<_Elem, _Ax> _Mybase;
    typedef _Traits traits_type;
    typedef typename _Mybase::_Alty _Alloc;
    typedef _Alloc allocator_type;
    typedef typename _Alloc::size_type size_type;
    typedef typename _Alloc::difference_type difference_type;
    typedef typename _Alloc::pointer pointer;
    typedef typename _Alloc::const_pointer const_pointer;
    typedef typename _Alloc::reference reference;
    typedef typename _Alloc::const_reference const_reference;
    typedef typename _Alloc::value_type value_type;
    typedef pointer iterator;
    typedef const_pointer const_iterator;
    static const size_type npos = (size_type)(-1);

    basic_string() : _Mybase() { _Tidy(); }
    explicit basic_string(const _Alloc& _Al) : _Mybase(_Al) { _Tidy(); }
    basic_string(const _Myt& _Right) : _Mybase(_Right) { _Tidy(); assign(_Right, 0, npos); }
    basic_string(const _Myt& _Right, size_type _Roff, size_type _Count = npos, const _Alloc& _Al = _Alloc())
        : _Mybase(_Al) { _Tidy(); assign(_Right, _Roff, _Count); }
    basic_string(const _Elem* _Ptr, size_type _Count) : _Mybase() { _Tidy(); assign(_Ptr, _Count); }
    basic_string(const _Elem* _Ptr) : _Mybase() { _Tidy(); assign(_Ptr); }
    basic_string(size_type _Count, _Elem _Ch) : _Mybase() { _Tidy(); assign(_Count, _Ch); }
    ~basic_string() { _Tidy(true); }

    _Myt& operator=(const _Myt& _Right) { return assign(_Right); }
    _Myt& operator=(const _Elem* _Ptr) { return assign(_Ptr); }
    _Myt& operator=(_Elem _Ch) { return assign(1, _Ch); }
    _Myt& operator+=(const _Myt& _Right) { return append(_Right); }
    _Myt& operator+=(const _Elem* _Ptr) { return append(_Ptr); }
    _Myt& operator+=(_Elem _Ch) { return append(1, _Ch); }

    _Myt& append(const _Myt& _Right) { return append(_Right, 0, npos); }
    _Myt& append(const _Myt& _Right, size_type _Roff, size_type _Count)
    {
        if (_Right.size() < _Roff)
            _String_base::_Xran();
        size_type _Num = _Right.size() - _Roff;
        if (_Num < _Count)
            _Count = _Num;
        return append(_Right._Myptr() + _Roff, _Count);
    }
    _Myt& append(const _Elem* _Ptr, size_type _Count)
    {
        if (_Inside(_Ptr))
            return append(*this, _Ptr - _Myptr(), _Count);
        if (npos - _Mysize <= _Count)
            _String_base::_Xlen();
        size_type _Num;
        if (0 < _Count && _Grow(_Num = _Mysize + _Count))
        {
            _Traits::copy(_Myptr() + _Mysize, _Ptr, _Count);
            _Eos(_Num);
        }
        return *this;
    }
    _Myt& append(const _Elem* _Ptr) { return append(_Ptr, _Traits::length(_Ptr)); }
    _Myt& append(size_type _Count, _Elem _Ch)
    {
        if (npos - _Mysize <= _Count)
            _String_base::_Xlen();
        size_type _Num;
        if (0 < _Count && _Grow(_Num = _Mysize + _Count))
        {
            _Traits::assign(_Myptr() + _Mysize, _Count, _Ch);
            _Eos(_Num);
        }
        return *this;
    }
    _Myt& assign(const _Myt& _Right) { return assign(_Right, 0, npos); }
    _Myt& assign(const _Myt& _Right, size_type _Roff, size_type _Count)
    {
        if (_Right.size() < _Roff)
            _String_base::_Xran();
        size_type _Num = _Right.size() - _Roff;
        if (_Count < _Num)
            _Num = _Count;
        if (this == &_Right)
            erase((size_type)(_Roff + _Num)), erase(0, _Roff);
        else if (_Grow(_Num))
        {
            _Traits::copy(_Myptr(), _Right._Myptr() + _Roff, _Num);
            _Eos(_Num);
        }
        return *this;
    }
    _Myt& assign(const _Elem* _Ptr, size_type _Count)
    {
        if (_Inside(_Ptr))
            return assign(*this, _Ptr - _Myptr(), _Count);
        if (_Grow(_Count))
        {
            _Traits::copy(_Myptr(), _Ptr, _Count);
            _Eos(_Count);
        }
        return *this;
    }
    _Myt& assign(const _Elem* _Ptr) { return assign(_Ptr, _Traits::length(_Ptr)); }
    _Myt& assign(size_type _Count, _Elem _Ch)
    {
        if (npos == _Count)
            _String_base::_Xlen();
        if (_Grow(_Count))
        {
            _Traits::assign(_Myptr(), _Count, _Ch);
            _Eos(_Count);
        }
        return *this;
    }
    _Myt& erase(size_type _Off = 0, size_type _Count = npos)
    {
        if (_Mysize < _Off)
            _String_base::_Xran();
        if (_Mysize - _Off < _Count)
            _Count = _Mysize - _Off;
        if (0 < _Count)
        {
            _Traits::move(_Myptr() + _Off, _Myptr() + _Off + _Count, _Mysize - _Off - _Count);
            size_type _Newsize = _Mysize - _Count;
            _Eos(_Newsize);
        }
        return *this;
    }
    void clear() { erase(0, npos); }
    void swap(_Myt& _Right)
    {
        _Myt _Tmp(_Right);
        _Right = *this;
        *this = _Tmp;
    }
    void reserve(size_type _Newcap = 0)
    {
        if (_Mysize <= _Newcap && _Myres != _Newcap)
        {
            size_type _Size = _Mysize;
            if (_Grow(_Newcap, true))
                _Eos(_Size);
        }
    }
    void resize(size_type _Newsize, _Elem _Ch = _Elem())
    {
        if (_Newsize <= _Mysize)
            erase(_Newsize);
        else
            append(_Newsize - _Mysize, _Ch);
    }

    const _Elem* c_str() const { return _Myptr(); }
    const _Elem* data() const { return _Myptr(); }
    size_type size() const { return _Mysize; }
    size_type length() const { return _Mysize; }
    bool empty() const { return _Mysize == 0; }
    size_type capacity() const { return _Myres; }
    size_type max_size() const
    {
        size_type _Num = _Mybase::_Alval.max_size();
        return _Num <= 1 ? 1 : _Num - 1;
    }
    allocator_type get_allocator() const { return _Mybase::_Alval; }
    iterator begin() { return _Myptr(); }
    const_iterator begin() const { return _Myptr(); }
    iterator end() { return _Myptr() + _Mysize; }
    const_iterator end() const { return _Myptr() + _Mysize; }
    reference operator[](size_type _Off) { return _Myptr()[_Off]; }
    const_reference operator[](size_type _Off) const { return _Myptr()[_Off]; }
    reference at(size_type _Off)
    {
        if (_Mysize <= _Off)
            _String_base::_Xran();
        return _Myptr()[_Off];
    }
    const_reference at(size_type _Off) const
    {
        if (_Mysize <= _Off)
            _String_base::_Xran();
        return _Myptr()[_Off];
    }
    _Myt substr(size_type _Off = 0, size_type _Count = npos) const { return _Myt(*this, _Off, _Count); }

    int compare(const _Myt& _Right) const { return compare(0, _Mysize, _Right._Myptr(), _Right.size()); }
    int compare(const _Elem* _Ptr) const { return compare(0, _Mysize, _Ptr, _Traits::length(_Ptr)); }
    int compare(size_type _Off, size_type _N0, const _Elem* _Ptr, size_type _Count) const
    {
        if (_Mysize < _Off)
            _String_base::_Xran();
        if (_Mysize - _Off < _N0)
            _N0 = _Mysize - _Off;
        size_type _Ans = _Traits::compare(_Myptr() + _Off, _Ptr, _N0 < _Count ? _N0 : _Count);
        return (int)_Ans != 0 ? (int)_Ans : _N0 < _Count ? -1 : _N0 == _Count ? 0 : +1;
    }
    size_type find(const _Elem* _Ptr, size_type _Off, size_type _Count) const
    {
        if (_Count == 0 && _Off <= _Mysize)
            return _Off;
        size_type _Nm;
        if (_Off < _Mysize && _Count <= (_Nm = _Mysize - _Off))
        {
            const _Elem *_Uptr, *_Vptr;
            for (_Nm -= _Count - 1, _Vptr = _Myptr() + _Off; (_Uptr = _Traits::find(_Vptr, _Nm, *_Ptr)) != 0;
                 _Nm -= _Uptr - _Vptr + 1, _Vptr = _Uptr + 1)
                if (_Traits::compare(_Uptr, _Ptr, _Count) == 0)
                    return _Uptr - _Myptr();
        }
        return npos;
    }
    size_type find(const _Myt& _Right, size_type _Off = 0) const { return find(_Right._Myptr(), _Off, _Right.size()); }
    size_type find(const _Elem* _Ptr, size_type _Off = 0) const { return find(_Ptr, _Off, _Traits::length(_Ptr)); }
    size_type find(_Elem _Ch, size_type _Off = 0) const { return find((const _Elem*)&_Ch, _Off, 1); }
    size_type rfind(const _Elem* _Ptr, size_type _Off, size_type _Count) const
    {
        if (_Count == 0)
            return _Off < _Mysize ? _Off : _Mysize;
        if (_Count <= _Mysize)
        {
            const _Elem* _Uptr = _Myptr() + (_Off < _Mysize - _Count ? _Off : _Mysize - _Count);
            for (;; --_Uptr)
                if (_Traits::eq(*_Uptr, *_Ptr) && _Traits::compare(_Uptr, _Ptr, _Count) == 0)
                    return _Uptr - _Myptr();
                else if (_Uptr == _Myptr())
                    break;
        }
        return npos;
    }
    size_type rfind(_Elem _Ch, size_type _Off = npos) const { return rfind((const _Elem*)&_Ch, _Off, 1); }
    size_type rfind(const _Elem* _Ptr, size_type _Off = npos) const { return rfind(_Ptr, _Off, _Traits::length(_Ptr)); }
    size_type find_last_of(_Elem _Ch, size_type _Off = npos) const { return rfind(_Ch, _Off); }
    size_type find_first_of(_Elem _Ch, size_type _Off = 0) const { return find(_Ch, _Off); }

  private:
    enum _Mi
    {
        _BUF_SIZE = 16 / sizeof(_Elem) < 1 ? 1 : 16 / sizeof(_Elem),
        _ALLOC_MASK = sizeof(_Elem) <= 1 ? 15 : sizeof(_Elem) <= 2 ? 7 : sizeof(_Elem) <= 4 ? 3 : sizeof(_Elem) <= 8 ? 1 : 0
    };
    void _Copy(size_type _Newsize, size_type _Oldlen)
    {
        size_type _Newres = _Newsize | _ALLOC_MASK;
        if (max_size() < _Newres)
            _Newres = _Newsize;
        else if (_Newres / 3 < _Myres / 2 && _Myres <= max_size() - _Myres / 2)
            _Newres = _Myres + _Myres / 2;
        _Elem* _Ptr = _Mybase::_Alval.allocate(_Newres + 1);
        if (0 < _Oldlen)
            _Traits::copy(_Ptr, _Myptr(), _Oldlen);
        _Tidy(true);
        _Bx._Ptr = _Ptr;
        _Myres = _Newres;
        _Eos(_Oldlen);
    }
    void _Eos(size_type _Newsize) { _Traits::assign(_Myptr()[_Mysize = _Newsize], _Elem()); }
    bool _Grow(size_type _Newsize, bool _Trim = false)
    {
        if (max_size() < _Newsize)
            _String_base::_Xlen();
        if (_Myres < _Newsize)
            _Copy(_Newsize, _Mysize);
        else if (_Trim && _Newsize < _BUF_SIZE)
            _Tidy(true, _Newsize < _Mysize ? _Newsize : _Mysize);
        else if (_Newsize == 0)
            _Eos(0);
        return 0 < _Newsize;
    }
    bool _Inside(const _Elem* _Ptr) const
    {
        return !(_Ptr == 0 || _Ptr < _Myptr() || _Myptr() + _Mysize <= _Ptr);
    }
    void _Tidy(bool _Built = false, size_type _Newsize = 0)
    {
        if (!_Built)
            ;
        else if (_BUF_SIZE <= _Myres)
        {
            _Elem* _Ptr = _Bx._Ptr;
            if (0 < _Newsize)
                _Traits::copy(_Bx._Buf, _Ptr, _Newsize);
            _Mybase::_Alval.deallocate(_Ptr, _Myres + 1);
        }
        _Myres = _BUF_SIZE - 1;
        _Eos(_Newsize);
    }
    union _Bxty
    {
        _Elem _Buf[_BUF_SIZE];
        _Elem* _Ptr;
    } _Bx;
    _Elem* _Myptr() { return _BUF_SIZE <= _Myres ? _Bx._Ptr : _Bx._Buf; }
    const _Elem* _Myptr() const { return _BUF_SIZE <= _Myres ? _Bx._Ptr : _Bx._Buf; }
    size_type _Mysize;
    size_type _Myres;
};
typedef basic_string<char> string;

template <class E, class T, class A> inline bool operator==(const basic_string<E, T, A>& a, const basic_string<E, T, A>& b) { return a.compare(b) == 0; }
template <class E, class T, class A> inline bool operator==(const E* a, const basic_string<E, T, A>& b) { return b.compare(a) == 0; }
template <class E, class T, class A> inline bool operator==(const basic_string<E, T, A>& a, const E* b) { return a.compare(b) == 0; }
template <class E, class T, class A> inline bool operator!=(const basic_string<E, T, A>& a, const basic_string<E, T, A>& b) { return !(a == b); }
template <class E, class T, class A> inline bool operator!=(const E* a, const basic_string<E, T, A>& b) { return !(a == b); }
template <class E, class T, class A> inline bool operator!=(const basic_string<E, T, A>& a, const E* b) { return !(a == b); }
template <class E, class T, class A> inline bool operator<(const basic_string<E, T, A>& a, const basic_string<E, T, A>& b) { return a.compare(b) < 0; }
template <class E, class T, class A> inline bool operator<(const E* a, const basic_string<E, T, A>& b) { return b.compare(a) > 0; }
template <class E, class T, class A> inline bool operator<(const basic_string<E, T, A>& a, const E* b) { return a.compare(b) < 0; }
template <class E, class T, class A> inline bool operator>(const basic_string<E, T, A>& a, const basic_string<E, T, A>& b) { return b < a; }
template <class E, class T, class A> inline bool operator<=(const basic_string<E, T, A>& a, const basic_string<E, T, A>& b) { return !(b < a); }
template <class E, class T, class A> inline bool operator>=(const basic_string<E, T, A>& a, const basic_string<E, T, A>& b) { return !(a < b); }
template <class E, class T, class A>
inline basic_string<E, T, A> operator+(const basic_string<E, T, A>& a, const basic_string<E, T, A>& b)
{
    basic_string<E, T, A> r(a);
    r += b;
    return r;
}
template <class E, class T, class A> inline basic_string<E, T, A> operator+(const basic_string<E, T, A>& a, const E* b)
{
    basic_string<E, T, A> r(a);
    r += b;
    return r;
}
template <class E, class T, class A> inline basic_string<E, T, A> operator+(const E* a, const basic_string<E, T, A>& b)
{
    basic_string<E, T, A> r(a);
    r += b;
    return r;
}

// ---- exceptions ---------------------------------------------------------------------------------------------
class exception
{
  public:
    exception() throw() : _Mywhat(0), _Mydofree(false) {}
    exception(const char* const& _What) throw() : _Mywhat(_What), _Mydofree(false) {}
    exception(const exception& _Right) throw() : _Mywhat(_Right._Mywhat), _Mydofree(false) {}
    exception& operator=(const exception& _Right) throw()
    {
        _Mywhat = _Right._Mywhat;
        _Mydofree = false;
        return *this;
    }
    virtual ~exception() throw() {}
    virtual const char* what() const throw() { return _Mywhat ? _Mywhat : "unknown exception"; }

  private:
    const char* _Mywhat;
    bool _Mydofree;
};
class bad_alloc : public exception
{
  public:
    bad_alloc() throw() : exception("bad allocation") {}
};
#define _FNV_VC9_ERROR(NAME, BASE)                                                                                  \
    class NAME : public BASE                                                                                        \
    {                                                                                                               \
      public:                                                                                                       \
        explicit NAME(const string& _Message) : BASE(_Message) {}                                                   \
        virtual ~NAME() throw() {}                                                                                  \
    };
class logic_error : public exception
{
  public:
    explicit logic_error(const string& _Message) : _Str(_Message) {}
    virtual ~logic_error() throw() {}
    virtual const char* what() const throw() { return _Str.c_str(); }

  private:
    string _Str;
};
class runtime_error : public exception
{
  public:
    explicit runtime_error(const string& _Message) : _Str(_Message) {}
    virtual ~runtime_error() throw() {}
    virtual const char* what() const throw() { return _Str.c_str(); }

  private:
    string _Str;
};
_FNV_VC9_ERROR(domain_error, logic_error)
_FNV_VC9_ERROR(invalid_argument, logic_error)
_FNV_VC9_ERROR(length_error, logic_error)
_FNV_VC9_ERROR(out_of_range, logic_error)
_FNV_VC9_ERROR(range_error, runtime_error)
_FNV_VC9_ERROR(overflow_error, runtime_error)
_FNV_VC9_ERROR(underflow_error, runtime_error)
#undef _FNV_VC9_ERROR

inline void _String_base::_Xran() { throw out_of_range("invalid string position"); }
inline void _String_base::_Xlen() { throw length_error("string too long"); }
}
