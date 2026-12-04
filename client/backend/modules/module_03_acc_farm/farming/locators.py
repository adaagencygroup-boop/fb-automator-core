FARM_COMMON = {
    "blocked_dialog": [
        '//div[@role="dialog" or @role="alertdialog"][.//*[contains(., "tạm thời bị chặn") or contains(., "bị chặn sử dụng") '
        'or contains(., "Bạn không thể sử dụng tính năng này") or contains(., "không thể tham gia nhóm lúc này") '
        'or contains(., "temporarily blocked") or contains(., "can\'t use this feature") or contains(., "can’t use this feature") '
        'or contains(., "can\'t join groups right now") or contains(., "can’t join groups right now")]]',
    ],
    "notice_dialog": [
        '//div[@role="dialog" or @role="alertdialog"][.//*[contains(., "added a restriction") '
        'or contains(., "can\'t create multiple sessions") or contains(., "can’t create multiple sessions") '
        'or contains(., "đã thêm hạn chế") or contains(., "không thể tạo nhiều phiên")]]'
        '[not(.//*[normalize-space()="Unread" or normalize-space()="Chưa đọc"])]',
    ],
    "notice_close": [
        './/div[@role="button" and (@aria-label="Close" or @aria-label="Đóng")]',
    ],
    "unavailable_page": [
        '//*[normalize-space()="This content isn\'t available right now" or normalize-space()="This content isn’t available right now" '
        'or normalize-space()="This page isn\'t available" or normalize-space()="This page isn’t available" '
        'or normalize-space()="Nội dung này hiện không hiển thị" or normalize-space()="Bạn hiện không xem được nội dung này" '
        'or normalize-space()="Trang này không hiển thị"]',
    ],
    "dialog_close": [
        '//div[@role="dialog"]//div[@role="button" and (@aria-label="Đóng" or @aria-label="Close")]',
        '//div[@role="dialog"]//span[normalize-space()="Hủy" or normalize-space()="Cancel" or normalize-space()="Đóng" or normalize-space()="Close" or normalize-space()="OK"]/ancestor::div[@role="button"][1]',
    ],
    "any_dialog": ['//div[@role="dialog"]'],
}
FARM_WATCH = {
    "unmute_button": [
        '//div[@role="button" and (@aria-label="Bật tiếng" or @aria-label="Unmute")]',
    ],
    "next_reel": [
        '//div[@role="button" and (@aria-label="Next card" or @aria-label="Next Card" or @aria-label="Thẻ tiếp theo")]',
    ],
}
REACTION_BUTTON = '//*[@aria-label="{kind}" or @aria-label="{vi}"]'
REACTION_NAMES_VI = {"Like": "Thích", "Love": "Yêu thích", "Care": "Thương thương", "Haha": "Haha", "Wow": "Wow",
                    "Sad": "Buồn", "Angry": "Phẫn nộ"}
FARM_STORY = {
    "tray_cards": [
        '//div[@aria-label="stories tray" or @aria-label="Stories" or @aria-label="khay tin" or @aria-label="Tin"]'
        '//a[contains(@href, "/stories/") and not(contains(@href, "/stories/create"))]',
        '//a[@aria-label and contains(@href, "/stories/") and not(contains(@href, "/stories/create"))]',
    ],
    "next": [
        '//div[@role="button" and (@aria-label="Next card" or @aria-label="Next Card" or @aria-label="Thẻ tiếp theo")]',
        '//div[@role="button" and (@aria-label="Next Bucket" or @aria-label="Next bucket" or @aria-label="Tin tiếp theo")]',
    ],
}
FARM_FRIEND = {
    "add_friend_buttons": [
        '//div[@role="button" and (@aria-label="Thêm bạn bè" or @aria-label="Add friend" or @aria-label="Add Friend")]',
        '//span[normalize-space()="Thêm bạn bè" or normalize-space()="Add friend" or normalize-space()="Add Friend"]/ancestor::div[@role="button"][1]',
        '//div[@role="button" and (starts-with(@aria-label, "Thêm bạn bè ") or starts-with(@aria-label, "Add Friend ") or starts-with(@aria-label, "Add friend "))]',
    ],
    "profile_loaded": [
        '//*[starts-with(@aria-label, "Search ") and (contains(@aria-label, "\'s profile") or contains(@aria-label, "’s profile"))]',
        '//div[@role="button" and (starts-with(@aria-label, "Add Friend ") or starts-with(@aria-label, "Add friend ") '
        'or starts-with(@aria-label, "Cancel Request ") or starts-with(@aria-label, "Cancel request ") '
        'or @aria-label="Friends" or @aria-label="Bạn bè")]',
    ],
    "know_person_dialog": [
        '//div[@role="dialog"][.//*[contains(., "có biết") or contains(., "Do you know")]]',
    ],
}
FARM_GROUP = {
    "join_buttons": [
        '//div[@role="button" and (@aria-label="Tham gia nhóm" or @aria-label="Join group" or @aria-label="Join Group")]',
        '//span[normalize-space()="Tham gia nhóm" or normalize-space()="Join group" or normalize-space()="Join Group"]/ancestor::div[@role="button"][1]',
        '//div[@role="button" and (starts-with(@aria-label, "Tham gia nhóm") or starts-with(@aria-label, "Join group") or starts-with(@aria-label, "Join Group"))]',
    ],
    "page_join_button": [
        '//div[@role="button" and (@aria-label="Join group" or @aria-label="Join Group" or @aria-label="Tham gia nhóm")]',
        '//span[normalize-space()="Join group" or normalize-space()="Join Group" or normalize-space()="Tham gia nhóm"]'
        '/ancestor::div[@role="button"][1][not(@aria-label) or @aria-label="Join group" or @aria-label="Join Group" '
        'or @aria-label="Tham gia nhóm"]',
    ],
    "page_loaded": [
        '//div[@role="button" and (@aria-label="Join group" or @aria-label="Join Group" or @aria-label="Tham gia nhóm" '
        'or @aria-label="Joined" or @aria-label="Đã tham gia" or @aria-label="Share group")]',
        '//span[normalize-space()="Joined" or normalize-space()="Đã tham gia" or normalize-space()="Cancel request" '
        'or normalize-space()="Cancel Request" or normalize-space()="Hủy yêu cầu"]/ancestor::div[@role="button"][1]',
    ],
    "open_dialog": [
        '//div[@role="dialog"][.//span[normalize-space()="Gửi" or normalize-space()="Submit"] '
        'or .//textarea or .//input[@type="text" or @type="checkbox" or @type="radio"] '
        'or .//div[@role="checkbox" or @role="radio" or @contenteditable="true"]]',
    ],
    "dialog_text_inputs": './/textarea | .//input[@type="text"] | .//div[@contenteditable="true"] | .//div[@role="radio"] | .//input[@type="radio"]',
    "dialog_checkboxes": './/input[@type="checkbox"] | .//div[@role="checkbox"]',
    "dialog_submit": './/span[normalize-space()="Gửi" or normalize-space()="Submit"]/ancestor::div[@role="button"][1]',
}
FARM_LEAVE = {
    "more_buttons": ['//div[@role="main"]//div[@role="button" and (@aria-label="More" or @aria-label="Xem thêm")]'],
    "see_all": [
        '//*[@role="navigation"]//*[(@role="button" or @role="link") and (normalize-space()="See all" or normalize-space()="See All" '
        'or normalize-space()="Xem tất cả")]',
        '//*[@role="navigation"]//span[normalize-space()="See all" or normalize-space()="See All" or normalize-space()="Xem tất cả"]',
    ],
    "menu_leave": [
        '//div[@role="menuitem"][.//span[normalize-space()="Leave group" or normalize-space()="Rời nhóm"]]',
        '//div[@role="menuitem" and (normalize-space()="Leave group" or normalize-space()="Rời nhóm")]',
    ],
    "dialog": [
        '//div[@role="dialog"][.//*[normalize-space()="Leave group?" or normalize-space()="Delete group by leaving?" '
        'or normalize-space()="Rời nhóm?"]]',
    ],
    "dialog_confirm": './/div[@role="button"][.//span[normalize-space()="Leave group" or normalize-space()="Rời nhóm" '
                      'or normalize-space()="Rời khỏi nhóm"]]'
                      ' | .//div[@role="button" and (@aria-label="Leave group" or @aria-label="Rời nhóm" or @aria-label="Rời khỏi nhóm")]',
    "dialog_cancel": './/div[@role="button"][.//span[normalize-space()="Cancel" or normalize-space()="Hủy" or normalize-space()="Huỷ"]]'
                    ' | .//div[@role="button" and (@aria-label="Cancel" or @aria-label="Hủy" or @aria-label="Huỷ")]',
}
FARM_NOTIF = {
    "bell_button": [
        '//div[@role="navigation" or @role="banner"]//*[(@role="button" or @role="link" or self::a) and (starts-with(@aria-label, "Thông báo") or starts-with(@aria-label, "Notifications"))]',
        '//*[(@role="button" or @role="link" or self::a) and (starts-with(@aria-label, "Thông báo") or starts-with(@aria-label, "Notifications"))]',
    ],
    "panel": [
        '//div[@role="dialog"][.//*[normalize-space()="Unread" or normalize-space()="Chưa đọc"]]',
    ],
    "unread_items": [
        '//div[@role="dialog"]//div[@role="row"][.//*[normalize-space()="Chưa đọc" or normalize-space()="Unread"]]//a[@role="link"]',
        '//div[@role="dialog"]//a[@role="link"][.//*[normalize-space()="Chưa đọc" or normalize-space()="Unread"]]',
    ],
}