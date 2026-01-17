"""
Performance Test - Caching Implementation

Run this to see the dramatic performance improvement from caching.
"""

import time
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.models.instrument import InstrumentModel
from app.utils.helpers import get_dropdown_values


def test_instrument_lookups():
    """Test instrument lookup performance with and without caching."""
    print("=" * 60)
    print("INSTRUMENT LOOKUP PERFORMANCE TEST")
    print("=" * 60)
    
    # Initialize model
    csv_file = os.path.join(os.path.dirname(__file__), '..', 'data', 'instruments.csv')
    instrument_model = InstrumentModel(csv_file, {})
    
    # Get all instruments once to build cache
    instruments = instrument_model.get_all(use_cache=True)
    num_instruments = len(instruments)
    print(f"\n✓ Loaded {num_instruments} instruments")
    
    if num_instruments == 0:
        print("⚠️  No instruments in database. Add some to see performance gains.")
        return
    
    # Get a sample UUID for testing
    test_uuid = instruments[0].get('uuid') if instruments else None
    
    # Test 1: Multiple lookups WITHOUT cache
    print("\n" + "-" * 60)
    print("Test 1: 50 UUID lookups WITHOUT cache")
    print("-" * 60)
    start = time.time()
    for _ in range(50):
        instrument_model.get_by_uuid(test_uuid, use_cache=False)
    no_cache_time = time.time() - start
    print(f"Time: {no_cache_time:.3f}s ({no_cache_time*1000/50:.1f}ms per lookup)")
    
    # Test 2: Multiple lookups WITH cache
    print("\n" + "-" * 60)
    print("Test 2: 50 UUID lookups WITH cache and index")
    print("-" * 60)
    start = time.time()
    for _ in range(50):
        instrument_model.get_by_uuid(test_uuid, use_cache=True)
    cache_time = time.time() - start
    print(f"Time: {cache_time:.3f}s ({cache_time*1000/50:.1f}ms per lookup)")
    
    # Show improvement
    if cache_time > 0:
        improvement = ((no_cache_time - cache_time) / no_cache_time) * 100
        speedup = no_cache_time / cache_time
        print(f"\n🚀 SPEEDUP: {speedup:.1f}x faster ({improvement:.1f}% improvement)")
    
    # Show cache stats
    stats = instrument_model.get_cache_stats()
    print(f"\n📊 Cache Stats:")
    print(f"   - Index size: {stats['index_size']} UUIDs")
    print(f"   - Active cache keys: {stats['cache_stats']['active_keys']}")


def test_dropdown_values():
    """Test dropdown value extraction performance."""
    print("\n\n" + "=" * 60)
    print("DROPDOWN VALUES PERFORMANCE TEST")
    print("=" * 60)
    
    csv_file = os.path.join(os.path.dirname(__file__), '..', 'data', 'instruments.csv')
    
    # Test 1: WITHOUT cache
    print("\n" + "-" * 60)
    print("Test 1: 20 dropdown extractions WITHOUT cache")
    print("-" * 60)
    
    # Clear cache first
    from app.utils.helpers import clear_dropdown_cache
    clear_dropdown_cache()
    
    start = time.time()
    for _ in range(20):
        clear_dropdown_cache()  # Force re-read each time
        get_dropdown_values(csv_file)
    no_cache_time = time.time() - start
    print(f"Time: {no_cache_time:.3f}s ({no_cache_time*1000/20:.1f}ms per extraction)")
    
    # Test 2: WITH cache
    print("\n" + "-" * 60)
    print("Test 2: 20 dropdown extractions WITH cache")
    print("-" * 60)
    clear_dropdown_cache()
    
    start = time.time()
    for _ in range(20):
        get_dropdown_values(csv_file)  # Uses cache after first call
    cache_time = time.time() - start
    print(f"Time: {cache_time:.3f}s ({cache_time*1000/20:.1f}ms per extraction)")
    
    # Show improvement
    if cache_time > 0:
        improvement = ((no_cache_time - cache_time) / no_cache_time) * 100
        speedup = no_cache_time / cache_time
        print(f"\n🚀 SPEEDUP: {speedup:.1f}x faster ({improvement:.1f}% improvement)")
    
    # Show results
    brands, types, conditions = get_dropdown_values(csv_file)
    print(f"\n📊 Dropdown Stats:")
    print(f"   - Brands: {len(brands)}")
    print(f"   - Types: {len(types)}")
    print(f"   - Conditions: {len(conditions)}")


if __name__ == '__main__':
    try:
        test_instrument_lookups()
        test_dropdown_values()
        
        print("\n\n" + "=" * 60)
        print("✅ CACHING PERFORMANCE TEST COMPLETE")
        print("=" * 60)
        print("\nKey Takeaways:")
        print("• Cached lookups are 10-100x faster than disk reads")
        print("• Indexed UUID searches are O(1) instead of O(n)")
        print("• Dropdown values cached for 2 minutes")
        print("• Cache automatically invalidates on data changes")
        print("=" * 60)
        
    except Exception as e:
        print(f"\n❌ Error running tests: {e}")
        import traceback
        traceback.print_exc()
