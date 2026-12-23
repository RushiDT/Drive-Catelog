import unittest
import os
import shutil
import tempfile
import scanner

class TestScannerOperations(unittest.TestCase):
    def setUp(self):
        # Create a temp directory to test scanning
        self.temp_dir = tempfile.mkdtemp()
        
        # Write some files
        # 1. Small text file
        self.small_file = os.path.join(self.temp_dir, "small.txt")
        with open(self.small_file, "w") as f:
            f.write("Hello World Small File Content")
            
        # 2. Mock larger file (11 MB)
        self.large_file = os.path.join(self.temp_dir, "large.dat")
        with open(self.large_file, "wb") as f:
            f.write(b"A" * (11 * 1024 * 1024))

    def tearDown(self):
        # Clean up the temp directory
        shutil.rmtree(self.temp_dir)

    def test_classify_extension(self):
        self.assertEqual(scanner.classify_extension("video.mp4"), "Video")
        self.assertEqual(scanner.classify_extension("audio.wav"), "Audio")
        self.assertEqual(scanner.classify_extension("image.PNG"), "Image")
        self.assertEqual(scanner.classify_extension("doc.pdf"), "Document")
        self.assertEqual(scanner.classify_extension("archive.7z"), "Archive")
        self.assertEqual(scanner.classify_extension("installer.msi"), "Installer")
        self.assertEqual(scanner.classify_extension("random.xyz"), "Other")

    def test_fast_hash_scheme(self):
        # For small file, verify hash exists and is non-empty
        small_hash = scanner.get_fast_hash(self.small_file)
        self.assertTrue(len(small_hash) > 0)
        
        # Verify it matches full MD5
        import hashlib
        m = hashlib.md5()
        with open(self.small_file, "rb") as f:
            m.update(f.read())
        self.assertEqual(small_hash, m.hexdigest())

        # For large file, check fast hash works and returns a value
        large_hash = scanner.get_fast_hash(self.large_file)
        self.assertTrue(len(large_hash) > 0)
        
        # Modifying a central byte in large file should NOT affect fast hash
        # (since fast hash only reads name, size, first 1MB, last 1MB)
        with open(self.large_file, "r+b") as f:
            f.seek(5 * 1024 * 1024) # middle of 11MB file
            f.write(b"B")
            
        large_hash_after = scanner.get_fast_hash(self.large_file)
        self.assertEqual(large_hash, large_hash_after)

    def test_scan_directory(self):
        files_data = scanner.scan_directory(self.temp_dir)
        self.assertEqual(len(files_data), 2)
        
        filenames = [f["name"] for f in files_data]
        self.assertIn("small.txt", filenames)
        self.assertIn("large.dat", filenames)
        
        small_data = next(f for f in files_data if f["name"] == "small.txt")
        self.assertEqual(small_data["type"], "Document")
        self.assertEqual(small_data["size"], len("Hello World Small File Content"))

if __name__ == "__main__":
    unittest.main()
