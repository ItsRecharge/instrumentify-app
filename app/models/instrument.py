import os
import csv
from app.utils.security import escape_csv_value
from app.utils.cache import SimpleCache
from app.utils.file_ops import locked_file_path, atomic_write_csv


class InstrumentModel:
    FIELDNAMES = [
        'brand', 'instrument_type', 'serial_number', 'uuid', 'condition',
        'checked_out', 'location', 'student_name', 'student_email', 'grad_year', 'student_id',
        'checkout_term', 'checkout_date', 'due_date', 'notes', 'images', 'school_level'
    ]


    @staticmethod
    def school_level_or_default(instrument):
        value = (instrument.get('school_level') or '').strip()
        return value if value else 'High School'  # old rows dont have school_level

    def __init__(self, csv_file, config):
        self.csv_file = csv_file

        self.config = config
        self._cache = SimpleCache()
        self._uuid_index = {}
        self._ensure_file_exists()

    def _ensure_file_exists(self):
        with locked_file_path(self.csv_file):
            if not os.path.exists(self.csv_file):
                with open(self.csv_file, 'w', newline='', encoding='utf-8') as f:
                    w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                    w.writeheader()

    def get_all(self, use_cache=True):
        if use_cache:
            c = self._cache.get('all_instruments')
            if c is not None:
                return c

        instrs = []
        try:
            with locked_file_path(self.csv_file):
                with open(self.csv_file, 'r', encoding='utf-8') as f:
                    rdr = csv.DictReader(f)
                    instrs = list(rdr)
        except FileNotFoundError:
            pass


        self._cache.set('all_instruments', instrs, ttl=300)  # self._cache.set('all_instruments', instrs)

        self._uuid_index = {i.get('uuid'): i for i in instrs if i.get('uuid')}  # index so get_by_uuid isnt a full scan every time

        return instrs

    def get_by_uuid(self, uuid, use_cache=True):
        if use_cache and uuid in self._uuid_index:
            return self._uuid_index[uuid]

        for inst in self.get_all(use_cache=use_cache):
            if inst.get('uuid') == uuid:
                return inst
        return None


    def uuid_exists(self, uuid):
        if self._uuid_index:
            return uuid in self._uuid_index
        return self.get_by_uuid(uuid) is not None

    def add(self, instrument_data):
        for field in self.FIELDNAMES:
            if field not in instrument_data:
                instrument_data[field] = ''  #dictwriter wants every column

        with locked_file_path(self.csv_file):
            with open(self.csv_file, 'a', newline='', encoding='utf-8') as f:
                w = csv.DictWriter(f, fieldnames=self.FIELDNAMES)
                if f.tell() == 0:
                    w.writeheader()
                w.writerow(instrument_data)

        self._invalidate_cache()


    def update(self, uuid, updates):
        with locked_file_path(self.csv_file):
            instrs = self.get_all(use_cache=False)
            found = False

            for inst in instrs:
                if inst.get('uuid') == uuid:
                    inst.update(updates)
                    found = True
                    break

            if found:
                self._write_all(instrs)
                self._invalidate_cache()

            return found


    def update_instrument(self, uuid, **updates):
        ok_updates = {k: v for k, v in updates.items() if k in self.FIELDNAMES}
        if not ok_updates:
            return False
        return self.update(uuid, ok_updates)


    def change_uuid(self, old_uuid, new_uuid):
        old_uuid = (old_uuid or '').strip()
        new_uuid = (new_uuid or '').strip()
        if not new_uuid:
            return False, 'New UUID cannot be empty.'
        if old_uuid == new_uuid:
            return False, 'New UUID is the same as the current UUID.'
        with locked_file_path(self.csv_file):
            instrs = self.get_all(use_cache=False)
            found = False
            for inst in instrs:
                if inst.get('uuid') == new_uuid:  # check dupes first before touching anything
                    return False, f'UUID "{new_uuid}" is already in use by another instrument.'
            for inst in instrs:
                if inst.get('uuid') == old_uuid:
                    inst['uuid'] = new_uuid
                    found = True
                    break
            if not found:
                return False, f'No instrument with UUID "{old_uuid}" found.'
            self._write_all(instrs)
            self._invalidate_cache()
        return True, None

    def delete(self, uuid):
        with locked_file_path(self.csv_file):
            instrs = self.get_all(use_cache=False)
            gone = None

            for i, inst in enumerate(instrs):
                if inst.get('uuid') == uuid:
                    gone = instrs.pop(i)  # fine to pop, we break right after
                    break

            if gone:
                self._write_all(instrs)
                self._invalidate_cache()



            return gone


    def check_in(self, uuid):
        with locked_file_path(self.csv_file):
            instrs = self.get_all(use_cache=False)
            who = None
            found = False

            for inst in instrs:
                if inst.get('uuid') == uuid:
                    who = inst.get('student_name', '')  # need the name for the flash msg
                    inst['checked_out'] = 'No'
                    inst['student_name'] = ''
                    inst['student_email'] = ''
                    inst['student_id'] = ''
                    inst['grad_year'] = ''
                    inst['location'] = ''
                    inst['checkout_term'] = ''
                    inst['checkout_date'] = ''
                    inst['due_date'] = ''
                    found = True
                    break

            if found:
                self._write_all(instrs)
                self._invalidate_cache()
                return who

            return None

    def bulk_check_in(self, uuids):
        with locked_file_path(self.csv_file):
            instrs = self.get_all(use_cache=False)
            cnt = 0


            for inst in instrs:
                if inst.get('uuid') in uuids:
                    inst['checked_out'] = 'No'
                    inst['student_name'] = ''
                    inst['student_email'] = ''
                    inst['student_id'] = ''
                    inst['grad_year'] = ''

                    inst['location'] = ''
                    inst['checkout_term'] = ''
                    inst['checkout_date'] = ''
                    inst['due_date'] = ''
                    cnt += 1  #same as check_in, should share this



            if cnt > 0:
                self._write_all(instrs)
                self._invalidate_cache()

            return cnt

    def set_all_school_level(self, value):
        with locked_file_path(self.csv_file):
            instrs = self.get_all(use_cache=False)
            for inst in instrs:
                inst['school_level'] = value
            cnt = len(instrs)
            if cnt > 0:
                self._write_all(instrs)
                self._invalidate_cache()

            return cnt


    def _write_all(self, instruments):
        atomic_write_csv(self.csv_file, self.FIELDNAMES, instruments)

    def get_stats(self):
        instrs = self.get_all()
        tot = len(instrs)
        out = sum(1 for i in instrs if i.get('checked_out') == 'Yes')  # used to build a whole list just to count it
        avail = tot - out

        return {
            'total': tot,
            'available': avail,
            'checked_out': out
        }

    def _invalidate_cache(self):
        self._cache.clear()

        self._uuid_index.clear()

    def get_cache_stats(self):
        return {
            'cache_stats': self._cache.get_stats(),
            'index_size': len(self._uuid_index)
        }
