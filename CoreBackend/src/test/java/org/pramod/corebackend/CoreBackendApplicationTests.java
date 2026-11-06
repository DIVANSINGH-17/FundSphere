package org.pramod.corebackend;

import org.junit.jupiter.api.Test;
import org.pramod.corebackend.migration.DeadlineEndOfDayMigration;
import org.pramod.corebackend.migration.GrantSearchDocumentMigration;
import org.pramod.corebackend.migration.PrimaryFieldCheckMigration;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

@SpringBootTest
@ActiveProfiles("test")
// PostgreSQL-specific startup migrations are outside this H2 context test.
@MockitoBean(types = {
        DeadlineEndOfDayMigration.class,
        GrantSearchDocumentMigration.class,
        PrimaryFieldCheckMigration.class
})
class CoreBackendApplicationTests {

    @Test
    void contextLoads() {
    }

}
