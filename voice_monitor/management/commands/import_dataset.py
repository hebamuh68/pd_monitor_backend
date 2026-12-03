"""
Import the trusted dataset results + voice files to the db
the values are taken from the results CSVs as they are, not recalculated

Usage:
    python manage.py import_dataset /path/to/pd-voice-features
"""
import csv
from pathlib import Path

from django.core.files import File
from django.core.files.storage import default_storage
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from voice_monitor.models import PdVoice, HcVoice
from voice_monitor.voice_types import GenderChoices, SourceChoices


# csv file name -> (model, voices folder, gender)
CSV_FILES = {
    'MM_HC_result.csv': (HcVoice, 'HC_AH', GenderChoices.MALE),
    'FM_HC_result.csv': (HcVoice, 'HC_AH', GenderChoices.FEMALE),
    'MM_PD_result.csv': (PdVoice, 'PD_AH', GenderChoices.MALE),
    'FM_PD_result.csv': (PdVoice, 'PD_AH', GenderChoices.FEMALE),
}


def find_voice_file(voices_dir, csv_id):
    """
    Match the csv ID to its .wav file.
        HC: '292J_HC'                -> AH_292J_<uuid>.wav
        PD: '545812844-<uuid>.wav_PD' -> AH_545812844-<uuid>.wav
    """
    if csv_id.endswith('.wav_PD'):
        matches = [voices_dir / f"AH_{csv_id.removesuffix('_PD')}"]
    else:
        matches = list(voices_dir.glob(f"AH_{csv_id.removesuffix('_HC')}_*.wav"))

    matches = [m for m in matches if m.is_file()]
    if len(matches) != 1:
        raise CommandError(f"Expected 1 voice file for '{csv_id}', found {len(matches)}")
    return matches[0]


class Command(BaseCommand):
    help = "Import the trusted voice dataset (results CSVs + .wav files)"

    def add_arguments(self, parser):
        parser.add_argument('dataset_dir', type=Path)

    @transaction.atomic
    def handle(self, *args, dataset_dir, **options):
        for csv_name, (Model, voices_folder, gender) in CSV_FILES.items():
            csv_path = dataset_dir / 'results' / csv_name
            voices_dir = dataset_dir / 'data' / voices_folder
            upload_to = Model._meta.get_field('voice').upload_to

            with open(csv_path, newline='') as f:
                rows = list(csv.DictReader(f))

            for row in rows:
                voice_path = find_voice_file(voices_dir, row['ID'])

                # copy the file to media once, re-running the command won't duplicate it
                storage_name = f"{upload_to}{voice_path.name}"
                if not default_storage.exists(storage_name):
                    with open(voice_path, 'rb') as voice_file:
                        default_storage.save(storage_name, File(voice_file))

                Model.objects.update_or_create(
                    id=voice_path.stem,
                    defaults={
                        'voice': storage_name,
                        'source': SourceChoices.TRUSTED,
                        'pitch': float(row['Pitch']),
                        'jitter': float(row['Jitter']),
                        'shimmer': float(row['Shimmer']),
                        'hnr': float(row['HNR']),
                        'gender': gender,
                    },
                )

            self.stdout.write(f"{csv_name}: {len(rows)} rows -> {Model._meta.db_table}")

        self.stdout.write(self.style.SUCCESS(
            f"Done. pd_voice: {PdVoice.objects.count()}, hc_voice: {HcVoice.objects.count()}"
        ))
