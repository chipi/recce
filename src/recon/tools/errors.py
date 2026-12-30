"""Why a program is not there. `str()` of each is one sentence for a person; `detail` is for
the log."""


class ProgramError(Exception):
    sentence = "Recce could not install the program."

    def __init__(self, detail: str = "", sentence: str | None = None) -> None:
        super().__init__(sentence or self.sentence)
        self.detail = detail


class NotOfferedError(ProgramError):
    sentence = "Recce has no download of this program for this computer."


class DamagedListError(ProgramError):
    sentence = "This build's list of programs is damaged. Install Recce again."


class AlreadyInstallingError(ProgramError):
    sentence = "This program is already being installed or removed."


class InstallCancelledError(ProgramError):
    sentence = "The download was stopped."


class NoNetworkError(ProgramError):
    sentence = "Could not reach GitHub. Check the connection and try again."


class InterruptedDownloadError(ProgramError):
    sentence = "The download was interrupted. Try again to go on where it stopped."


class FileGoneError(ProgramError):
    sentence = "The maker no longer offers this file. Update Recce."


class NotServedError(ProgramError):
    sentence = "GitHub did not hand out the file just now. Try again later."


class UntrustedAddressError(ProgramError):
    sentence = "The download was sent to an address Recce does not trust, so nothing was fetched."


class WrongFileError(ProgramError):
    sentence = "The file is not the one Recce knows, so it was deleted and nothing was installed."


class BadArchiveError(ProgramError):
    sentence = "The archive holds something Recce will not unpack, so nothing was installed."


class NotEnoughSpaceError(ProgramError):
    sentence = "There is not enough free space on this disk."


class CannotWriteError(ProgramError):
    sentence = "Recce could not write to its folder of programs."


class QuarantinedError(ProgramError):
    sentence = "macOS holds the downloaded program back and Recce could not release it."
