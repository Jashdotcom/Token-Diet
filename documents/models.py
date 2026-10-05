from django.db import models

class Documents(models.Model):
    title = models.CharField(max_length=255)
    file = models.FileField(upload_to='documents/')
    file_type = models.CharField(max_length=20)
    uploaded_at = models.DateTimeField(auto_now_add = True)
    status = models.CharField(max_length=20, default='uploaded')

    def __str__(self):
        return self.title