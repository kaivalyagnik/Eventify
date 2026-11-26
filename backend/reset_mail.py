"""Deliver password reset codes over authenticated, encrypted SMTP."""
import smtplib
import ssl
from email.message import EmailMessage


def send_reset_code(config, recipient, code):
    message = EmailMessage()
    message['From'] = config['SMTP_FROM']
    message['To'] = recipient
    message['Subject'] = 'Reset your Eventify password'
    message.set_content(
        'Enter this code on the Eventify password reset screen:\n\n'
        f'{code}\n\n'
        'The code expires in 15 minutes and can be used once. '
        'If you did not request a password reset, ignore this email.'
    )
    with smtplib.SMTP(config['SMTP_HOST'], int(config.get('SMTP_PORT') or 587), timeout=10) as mail:
        mail.starttls(context=ssl.create_default_context())
        if config.get('SMTP_USER'):
            mail.login(config['SMTP_USER'], config.get('SMTP_PASSWORD', ''))
        mail.send_message(message)
