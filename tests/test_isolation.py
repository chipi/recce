"""The test suite writes nothing on the machine it runs on."""


def test_nothing_a_test_writes_by_default_is_on_this_machine(tmp_path):
    from recon.agent.runner import default_cache_dir
    from recon.server.config import default_data_dir

    for folder in (default_cache_dir(), default_data_dir()):
        assert tmp_path in folder.parents
