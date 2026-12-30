"""Original Selenium booking flow, ported from autoReg.py.

Register still drives the live YouCanBook.me page: jump to the date, click
the first free slot, fill the form, confirm, and retry on the captcha
refresh popup. Dates in a job run one after another.
"""
import logging
import random
import time
from datetime import datetime, timedelta

from selenium import webdriver
from selenium.common.exceptions import (
    NoSuchElementException,
    StaleElementReferenceException,
    TimeoutException,
)
from selenium.webdriver.chrome.service import Service
from selenium.webdriver.common.action_chains import ActionChains
from selenium.webdriver.common.by import By
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.wait import WebDriverWait

from .availability import member_info_question_code
from .machines import MACHINE_BY_ID

logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
log = logging.getLogger("booking")


def iso_to_yymmdd(date_iso):
    year, month, day = date_iso.split("-")
    return f"{year[2:]}{month}{day}"


class AutoRegistor:
    def __init__(self, debug=False):
        self.monthDict = {
            1: "January", 2: "February", 3: "March", 4: "April", 5: "May", 6: "June",
            7: "July", 8: "August", 9: "September", 10: "October", 11: "November", 12: "December",
        }
        self.inv_monthDict = {self.monthDict[k]: k for k in self.monthDict.keys()}
        self.debug = debug
        self.non_headless = True
        log.info("Debug mode: %s", "ON" if self.debug else "OFF")
        log.info("Visible Chrome booking: ON")

    def _format_time_slot(self, raw_text):
        text = raw_text.strip()
        for fmt in ("%H:%M", "%I:%M %p", "%I:%M%p"):
            try:
                candidate = text.upper() if "%p" in fmt else text
                start_dt = datetime.strptime(candidate, fmt)
                end_dt = start_dt + timedelta(hours=1)
                if "%p" in fmt:
                    end_str = end_dt.strftime("%I:%M %p").lstrip("0")
                else:
                    end_str = end_dt.strftime("%H:%M")
                return f"{text} - {end_str}"
            except ValueError:
                continue
        return text

    def _build_jump_url(self, url, date):
        date_id = f"20{date[0:2]}-{date[2:4]}-{date[4:6]}"
        base_url = url.split("?")[0]
        return date_id, base_url, f"{base_url}?jumpDate={date_id}"

    def _select_project_option(self, project_element, project_name):
        options = project_element.find_elements(By.TAG_NAME, "option")
        if not options:
            log.error("No project options found in dropdown.")
            return None

        target = (project_name or "").strip()
        if target:
            target_lower = target.lower()
            for opt in options:
                opt_text = opt.text.strip().lower()
                opt_value = (opt.get_attribute("value") or "").strip().lower()
                if opt_text == target_lower or opt_value == target_lower:
                    log.info("Matched project option (exact): %s", opt.text.strip())
                    return opt
            for opt in options:
                if target_lower in opt.text.strip().lower():
                    log.info("Matched project option (partial): %s", opt.text.strip())
                    return opt
            available = [opt.text.strip() for opt in options]
            log.error("Project '%s' not found. Available options: %s", target, available)
            return None

        log.warning("No Project set; falling back to option index 8.")
        if len(options) > 8:
            return options[8]
        available = [opt.text.strip() for opt in options]
        log.error("Fallback option index 8 out of range (%s options). Available options: %s",
                  len(options), available)
        return None

    def _fill_member_info(self, driver, wait, subdomain, member_info):
        text = (member_info or "").strip()
        if not text:
            return
        code = None
        try:
            code = member_info_question_code(subdomain)
        except Exception as e:
            log.warning("Could not look up Member Information field: %s", e)
        selectors = []
        if code:
            selectors.append((By.CSS_SELECTOR, f"[data-testid='{code}']"))
        selectors.extend(
            [
                (By.XPATH, "//textarea[contains(@data-testid,'Q') and not(@data-testid='JOB')]"),
                (By.XPATH, "//*[contains(translate(., 'MEMBER', 'member'), 'member')]/following::textarea[1]"),
            ]
        )
        for by, selector in selectors:
            try:
                field = wait.until(EC.element_to_be_clickable((by, selector)))
                self._human_type(driver, field, text)
                log.info("Filled Member Information")
                return
            except Exception:
                continue
        log.info("Member Information field not found; continuing with original fields.")

    def _human_click(self, driver, element, click=True):
        driver.execute_script("arguments[0].scrollIntoView({block: 'center'});", element)
        time.sleep(0.1)
        try:
            actions = ActionChains(driver)
            actions.move_to_element(element)
            actions.move_by_offset(random.randint(-5, 5), random.randint(-5, 5))
            actions.pause(random.uniform(0.2, 0.5))
            if click:
                actions.click()
                actions.perform()
        except Exception as e:
            log.warning("Human click failed, falling back to standard click: %s", e)
            try:
                element.click()
            except Exception:
                driver.execute_script("arguments[0].click();", element)

    def _human_type(self, driver, element, text):
        self._human_click(driver, element)
        for char in text:
            element.send_keys(char)
            time.sleep(random.uniform(0.01, 0.1))

    def startBot(self, lastName, firstName, phoneNum, email, content, url, date, month,
                 projectName="", memberInfo="", subdomain="", all_slots=False):
        service = Service()
        options = webdriver.ChromeOptions()
        options.add_argument("--log-level=3")
        options.add_argument("--disable-logging")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-extensions")
        options.add_argument("--disable-default-apps")
        options.add_argument("--disable-sync")
        options.add_argument("--disable-background-networking")
        options.add_argument("--disable-client-side-phishing-detection")
        options.add_argument("--disable-component-extensions-with-background-pages")
        options.add_argument("--disable-features=TranslateUI")
        options.add_experimental_option("excludeSwitches", ["enable-logging"])
        options.add_experimental_option("useAutomationExtension", False)
        options.add_experimental_option("detach", True)

        driver = webdriver.Chrome(service=service, options=options)
        driver_closed = False
        ignored_exceptions = (NoSuchElementException, StaleElementReferenceException)
        wait = WebDriverWait(driver, timeout=2, poll_frequency=1, ignored_exceptions=ignored_exceptions)
        cookie_consent = True

        date_id, base_url, target_url = self._build_jump_url(url, date)
        consecutive_failures = 0
        max_consecutive_failures = 3
        result = {
            "ok": False,
            "date": date_id,
            "slot": "",
            "slots": [],
            "error": "booking did not complete",
        }

        def finish_if_booked(error):
            if result["slots"]:
                result["ok"] = True
                result["slot"] = ", ".join(result["slots"])
                result["error"] = error or ""
                return result
            result["error"] = error
            return result

        try:
            while True:
                driver.get(target_url)
                driver.implicitly_wait(10)

                if cookie_consent:
                    try:
                        wait.until(EC.presence_of_element_located(
                            (By.XPATH, "//div[@data-testid='cookie_consent']/div/p/button")
                        ))
                        cookie_btn = driver.find_element(
                            By.XPATH, "//div[@data-testid='cookie_consent']/div/p/button"
                        )
                        self._human_click(driver, cookie_btn)
                        time.sleep(0.2)
                        cookie_consent = False
                    except (NoSuchElementException, StaleElementReferenceException, TimeoutException):
                        log.warning("Cookie consent button not found or already clicked.")

                for i in range(3):
                    try:
                        wait.until(EC.presence_of_element_located((By.XPATH, f"//button[@id='{date_id}']")))
                        time.sleep(1)
                        target_element = driver.find_element(By.XPATH, f"//button[@id='{date_id}']")
                        log.info("Thread %s: Button located for %s", date_id, date_id)
                        self._human_click(driver, target_element)
                        break
                    except Exception:
                        log.warning("Thread %s: Failed to locate button for %s...", date_id, date_id)
                        if i == 2:
                            return finish_if_booked(f"could not open date {date_id}")

                try:
                    wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, "button.avl_slot-free")))
                except Exception:
                    log.warning("Thread %s: Failed to find time slot for %s...", date_id, date_id)
                    return finish_if_booked(f"no free slot found for {date_id}")

                log.info("Thread %s: Clicked date %s", date_id, date_id)
                target_elements = driver.find_elements(By.XPATH, '//button[contains(@class, "avl_slot-free")]')
                log.info("Thread %s: Possible time slots: %s", date_id, len(target_elements))

                if not target_elements:
                    log.warning("Thread %s: No time slots available for %s", date_id, date_id)
                    return finish_if_booked(f"no time slots available for {date_id}")

                time_slot = target_elements[0]
                time_slot_text = self._format_time_slot(time_slot.text)
                result["slot"] = time_slot_text
                driver.execute_script("arguments[0].click();", time_slot)

                time_delay = 0.25

                try:
                    wait.until(EC.presence_of_element_located(
                        (By.XPATH, '//div/div/div[@data-testid="Q5_group"]')
                    ))
                    log.info("Thread %s: Found project select", date_id)
                    project = driver.find_element(By.XPATH, '//div/div/div[@data-testid="Q5_group"]')
                except TimeoutException:
                    log.error("Thread %s: Project select not found, quitting driver.", date_id)
                    return finish_if_booked("project select not found")

                self._human_click(driver, project)

                project_select = self._select_project_option(project, projectName)
                if project_select is None:
                    log.error("Thread %s: Could not select project, quitting driver.", date_id)
                    return finish_if_booked("could not select project")
                time.sleep(time_delay)
                project_select.click()

                last_name_field = wait.until(EC.element_to_be_clickable((By.XPATH, "//div/input[@data-testid='LNAME']")))
                self._human_type(driver, last_name_field, lastName)
                time.sleep(time_delay)

                first_name_field = wait.until(EC.element_to_be_clickable((By.XPATH, "//div/input[@data-testid='FNAME']")))
                self._human_type(driver, first_name_field, firstName)
                time.sleep(time_delay)

                phone_field = wait.until(EC.element_to_be_clickable((By.XPATH, "//input[@data-testid='PHONE']")))
                self._human_type(driver, phone_field, phoneNum)
                time.sleep(time_delay)

                email_field = wait.until(EC.element_to_be_clickable((By.XPATH, "//div/input[@data-testid='EMAIL']")))
                self._human_type(driver, email_field, email)
                time.sleep(time_delay)

                job_field = wait.until(EC.element_to_be_clickable((By.XPATH, "//div/textarea[@data-testid='JOB']")))
                self._human_type(driver, job_field, content)
                time.sleep(time_delay)

                self._fill_member_info(driver, wait, subdomain, memberInfo)

                self._human_click(driver, driver.find_element(By.XPATH, "//div/div/input[@data-testid='Q8']"))
                driver.implicitly_wait(1.5)

                submit_count = 0
                while True:
                    submit_count += 1
                    if submit_count > 4:
                        log.error("Thread %s: Exceeded maximum submission attempts.", date_id)
                        return finish_if_booked("exceeded maximum submission attempts")
                    try:
                        confirm_btn = driver.find_element(By.XPATH, "//button[@data-testid='confirm_button']")
                        self._human_click(driver, confirm_btn)

                        try:
                            refresh_button_xpath = "//button[span[contains(text(), 'Refresh the page')]]"
                            refresh_btn = WebDriverWait(driver, 2).until(
                                EC.presence_of_element_located((By.XPATH, refresh_button_xpath))
                            )
                            driver.implicitly_wait(1)
                            log.warning("Thread %s: Captcha error detected. Clicking 'Refresh the page'.", date_id)
                            self._human_click(driver, refresh_btn)
                            continue
                        except Exception:
                            pass

                        break
                    except Exception:
                        log.warning("Thread %s: Failed to click confirm button", date_id)
                        driver.implicitly_wait(0.5)

                try:
                    confirm_wait = WebDriverWait(driver, timeout=8, poll_frequency=1, ignored_exceptions=ignored_exceptions)
                    confirm_wait.until(EC.presence_of_element_located((By.XPATH, "//div[@data-testid='bookingInformation']")))
                    consecutive_failures = 0
                    log.info("Thread %s: Submitted successfully for %s (%s)", date_id, date_id, time_slot_text)
                    result["slots"].append(time_slot_text)
                    result["slot"] = ", ".join(result["slots"])
                    result["ok"] = True
                    result["error"] = ""
                    if not all_slots:
                        break
                    log.info("Thread %s: Booking remaining slots for %s", date_id, date_id)
                    continue
                except Exception:
                    consecutive_failures += 1
                    log.warning(
                        "Thread %s: Failed to submit for %s (%s) (attempt %s/%s)",
                        date_id, date_id, time_slot_text, consecutive_failures, max_consecutive_failures,
                    )
                    if consecutive_failures >= max_consecutive_failures:
                        log.error("Thread %s: Stopping after %s consecutive failed attempts.",
                                  date_id, max_consecutive_failures)
                        return finish_if_booked("failed to confirm booking")
        finally:
            if not self.debug and not driver_closed:
                driver.quit()
        return result

    def register_dates(self, user_info, machine_id, dates, progress_cb=None, all_slots=True):
        machine = MACHINE_BY_ID[machine_id]
        results = []
        for date_iso in dates:
            yymmdd = iso_to_yymmdd(date_iso)
            month = int(date_iso[5:7])
            log.info("Booking %s on %s (%s)", date_iso, machine["name"],
                     "all slots" if all_slots else "first slot")
            try:
                detail = self.startBot(
                    lastName=user_info.get("Last Name", ""),
                    firstName=user_info.get("First Name", ""),
                    phoneNum=user_info.get("Phone Number", ""),
                    email=user_info.get("Email", ""),
                    content=user_info.get("Content", ""),
                    url=machine["url"],
                    date=yymmdd,
                    month=month,
                    projectName=user_info.get("Project", ""),
                    memberInfo=user_info.get("Member Information", ""),
                    subdomain=machine_id,
                    all_slots=all_slots,
                )
            except Exception as e:
                log.exception("Booking %s failed: %s", date_iso, e)
                detail = {"ok": False, "date": date_iso, "slot": "", "error": str(e)}
            detail["date_iso"] = date_iso
            results.append(detail)
            if progress_cb:
                progress_cb(detail, results)
        return results
